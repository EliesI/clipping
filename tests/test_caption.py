"""Description TikTok à la demande : paroles du clip monté, légende assemblée (crédit du stream, mention Clipy)."""
from types import SimpleNamespace

from clipfactory import caption
from clipfactory.db.models import Clip, ClipMetadata, Moment
from clipfactory.storage import transcript_key
from tests.helpers import FakeBrain, put_json


def _clip(session, video):
    m = Moment(video_id=video.id, start_s=10, end_s=20, score=8, hook="il craque", reason="r", title_idea="Le craquage",
               flags=[], selected=True, prompt_version="select/v1")
    c = Clip(video_id=video.id, moment=m, start_s=10.0, end_s=20.0)
    session.add(c)
    session.flush()
    words = [{"w": f" m{i}", "s": float(i), "e": i + 0.8, "p": 0.9} for i in range(40)]
    put_json(transcript_key(video.id), {"language": "fr", "duration": 40, "segments": [], "words": words})
    return c


def test_assemble_credit_and_clipy_mention():
    tags = ["#anyme", "#fyp"]
    assert caption.assemble(" Il craque 😳 ", tags, "Anyme023", True) == (
        "Il craque 😳\n\n🎬 Stream de Anyme023 — clip fait avec Clipy (clipy.fr)\n\n#anyme #fyp")
    assert caption.assemble("Il craque", tags, "Anyme023", False) == "Il craque\n\n🎬 Stream de Anyme023\n\n#anyme #fyp"
    assert caption.assemble("Il craque", tags, None, False) == "Il craque\n\n#anyme #fyp"     # fichier envoyé


def test_clip_text_follows_editor_trim_and_cuts(session, video, data_dir):
    c = _clip(session, video)
    assert caption.clip_text(c).split() == [f"m{i}" for i in range(10, 20)]
    montage = SimpleNamespace(trim=SimpleNamespace(start=12.0, end=18.0), cuts=[SimpleNamespace(start=14.0, end=16.0)])
    assert caption.clip_text(c, montage).split() == ["m12", "m13", "m16", "m17"]


def test_generate_stores_tiktok_description(session, video, data_dir):
    video.channel = "Anyme023"
    c = _clip(session, video)
    brain = FakeBrain([{"hook": "Il craque en plein live 😳", "hashtags": ["anyme", "#Anyme", "#twitch", "#fyp"],
                        "warning": "  "}])
    out = caption.generate(session, c, clipy=True, brain=brain)
    assert out == {"description": "Il craque en plein live 😳\n\n🎬 Stream de Anyme023 — clip fait avec Clipy (clipy.fr)"
                                  "\n\n#anyme #twitch #fyp", "hashtags": ["#anyme", "#twitch", "#fyp"], "warning": None}
    row = session.query(ClipMetadata).filter_by(clip_id=c.id, platform="tiktok").one()
    assert row.description == out["description"] and row.edited and row.prompt_version == "caption/v2"
    assert "m15" in brain.prompts[0] and "Anyme023" in brain.prompts[0]


def test_assemble_english_credit():
    assert caption.assemble("He rages", ["#fyp"], "Kai", True, "en") == (
        "He rages\n\n🎬 Stream by Kai — clip made with Clipy (clipy.fr)\n\n#fyp")


def test_assemble_french_unchanged():
    assert caption.assemble("Il craque", ["#fyp"], "Kai", True, "fr") == caption.assemble("Il craque", ["#fyp"], "Kai", True)


def test_generate_passes_language(session, video, data_dir):
    video.channel, video.language = "Kai", "en"
    c = _clip(session, video)
    brain = FakeBrain([{"hook": "He rages", "hashtags": ["#fyp"], "warning": None}])
    out = caption.generate(session, c, clipy=True, lang="en", brain=brain)
    assert "(en)" in brain.prompts[0]
    assert "🎬 Stream by Kai — clip made with Clipy (clipy.fr)" in out["description"]
