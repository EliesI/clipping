import json

from clipfactory.config import PlatformLimits, ProfileRules
from clipfactory.db.models import Clip, ClipMetadata, Moment, TaskKind
from clipfactory.pipeline.metadata import (
    PlatformMetaOut, finalize, merge_hashtags, normalize_hashtag, truncate, write_metadata,
)
from clipfactory.queue import enqueue
from clipfactory.storage import video_dir
from tests.helpers import FakeBrain

YT = PlatformLimits(has_title=True, max_title=100, max_description=5000, max_hashtags=3, hashtags_in_description=True)
TT = PlatformLimits(has_title=False, max_title=None, max_description=120, max_hashtags=5, hashtags_in_description=True)


def test_normalize_hashtag():
    assert normalize_hashtag("claude ia") == "#claudeia"
    assert normalize_hashtag("#Productivité!") == "#Productivité"
    assert normalize_hashtag("###") is None


def test_merge_hashtags_required_first_no_duplicates():
    assert merge_hashtags(["#ad", "clipping"], ["#IA", "#AD", "#Claude"]) == ["#ad", "#clipping", "#IA", "#Claude"]


def test_truncate_on_word_boundary():
    assert truncate("court", 10) == "court"
    assert truncate("un deux trois quatre", 12) == "un deux…"
    assert len(truncate("x" * 50, 10)) == 10


def test_finalize_youtube():
    meta = PlatformMetaOut(title="T" * 150, description="Regarde jusqu'à la fin", hashtags=["#a", "#b", "#c", "#d"])
    out = finalize(meta, YT, ProfileRules(required_hashtags=["#ad"]))
    assert len(out.title) <= 100
    assert out.hashtags == ["#ad", "#a", "#b"]
    assert out.description.endswith("#ad #a #b")


def test_finalize_tiktok_has_no_title_and_keeps_required_parts():
    rules = ProfileRules(required_hashtags=["#partenaire"], required_mentions=["@createur"],
                         caption_suffix="Lien en bio")
    meta = PlatformMetaOut(title="ignoré", description="mot " * 100, hashtags=["#x"])
    out = finalize(meta, TT, rules)
    assert out.title is None and len(out.description) <= 120
    assert "@createur" in out.description and "Lien en bio" in out.description
    assert out.description.endswith("#partenaire #x")


def add_clip(session, video, start, end, title="Titre"):
    m = Moment(video_id=video.id, start_s=start, end_s=end, score=8, hook="accroche", reason="r",
               title_idea=title, flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=start, end_s=end)
    session.add(c)
    session.flush()
    return c


def setup_transcript(video):
    words = [{"w": f" m{i}", "s": i * 0.5, "e": i * 0.5 + 0.4, "p": 0.9} for i in range(200)]
    d = video_dir(video.id)
    d.mkdir(parents=True, exist_ok=True)
    (d / "transcript.json").write_text(json.dumps({"language": "fr", "duration": 100, "segments": [], "words": words}))


def plat(title="Un titre", desc="Une légende", tags=("#ia",)):
    return {"title": title, "description": desc, "hashtags": list(tags)}


def test_write_metadata_for_each_platform(session, video, data_dir):
    setup_transcript(video)
    c = add_clip(session, video, 10.0, 40.4)
    brain = FakeBrain([{"clips": [{"clip_id": c.id, "hook_keyword": " m21 ", "tiktok": plat(), "youtube": plat(),
                                   "instagram": plat()}]}])
    t = enqueue(session, TaskKind.METADATA, video_id=video.id)
    session.commit()
    write_metadata(session, t, brain=brain)
    rows = {r.platform: r for r in session.query(ClipMetadata)}
    assert set(rows) == {"tiktok", "youtube", "instagram"}
    assert rows["youtube"].title == "Un titre" and rows["tiktok"].title is None
    assert rows["tiktok"].prompt_version == "metadata/v2"
    assert c.hook_keyword == "m21"  # mot-clé de l'accroche gardé sur le clip
    assert "m20" in brain.prompts[0]  # le texte du clip est transmis


def test_missing_clip_falls_back_to_title_idea(session, video, data_dir):
    setup_transcript(video)
    c = add_clip(session, video, 10.0, 40.4, title="Idée de titre")
    t = enqueue(session, TaskKind.METADATA, video_id=video.id)
    session.commit()
    write_metadata(session, t, brain=FakeBrain([{"clips": []}]))
    yt = session.query(ClipMetadata).filter_by(clip_id=c.id, platform="youtube").one()
    assert yt.title == "Idée de titre" and yt.description == "accroche"


def test_edited_rows_are_kept_and_payload_limits_clips(session, video, data_dir):
    setup_transcript(video)
    c1, c2 = add_clip(session, video, 10.0, 40.4), add_clip(session, video, 50.0, 80.4)
    session.add(ClipMetadata(clip_id=c1.id, platform="youtube", title="à la main", description="d",
                             hashtags=[], edited=True))
    session.flush()
    brain = FakeBrain([{"clips": [{"clip_id": c1.id, "youtube": plat(title="nouveau")}]}])
    t = enqueue(session, TaskKind.METADATA, video_id=video.id, payload={"clip_ids": [c1.id]})
    session.commit()
    write_metadata(session, t, brain=brain)
    assert session.query(ClipMetadata).filter_by(clip_id=c1.id, platform="youtube").one().title == "à la main"
    assert session.query(ClipMetadata).filter_by(clip_id=c2.id).count() == 0


def test_truncate_zero_limit_returns_empty():
    assert truncate("abc", 0) == ""
    assert truncate("abc", -3) == ""


def test_finalize_drops_body_when_required_block_fills_limit():
    limits = PlatformLimits(has_title=False, max_title=None, max_description=20, max_hashtags=5,
                            hashtags_in_description=True)
    rules = ProfileRules(required_hashtags=["#partenaire"], required_mentions=["@createur"], caption_suffix="Lien en bio")
    out = finalize(PlatformMetaOut(description="un long texte généré", hashtags=[]), limits, rules)
    assert out.description == "@createur\nLien en bio\n#partenaire"


def test_null_title_falls_back_to_title_idea(session, video, data_dir):
    setup_transcript(video)
    c = add_clip(session, video, 10.0, 40.4, title="Idée de titre")
    brain = FakeBrain([{"clips": [{"clip_id": c.id, "youtube": plat(title=None)}]}])
    t = enqueue(session, TaskKind.METADATA, video_id=video.id)
    session.commit()
    write_metadata(session, t, brain=brain)
    yt = session.query(ClipMetadata).filter_by(clip_id=c.id, platform="youtube").one()
    assert yt.title == "Idée de titre"


def test_invalid_answer_twice_falls_back_to_deterministic_metadata(session, video, data_dir):
    setup_transcript(video)
    c = add_clip(session, video, 10.0, 40.4, title="Idée de titre")
    t = enqueue(session, TaskKind.METADATA, video_id=video.id)
    session.commit()
    brain = FakeBrain([{"oops": 1}, {"oops": 2}])
    write_metadata(session, t, brain=brain)
    assert len(brain.prompts) == 2
    rows = {r.platform: r for r in session.query(ClipMetadata).filter_by(clip_id=c.id)}
    assert set(rows) == {"tiktok", "youtube", "instagram"}
    assert rows["youtube"].title == "Idée de titre" and rows["youtube"].description.startswith("accroche")
