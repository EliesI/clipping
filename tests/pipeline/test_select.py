import json

import pytest

from clipfactory.config import ProfileRules
from clipfactory.db.models import BrainCall, Clip, Moment, TaskKind, VideoState
from clipfactory.errors import PermanentError
from clipfactory.pipeline.select import (
    Candidate, chunk_segments, format_transcript, overlap_ratio, retain, select_moments, snap_bounds,
)
from clipfactory.queue import enqueue
from clipfactory.storage import transcript_key
from tests.helpers import FakeBrain, put_json


def make_words(n=200, step=0.5):
    return [{"w": f" m{i}", "s": i * step, "e": i * step + 0.4, "p": 0.9} for i in range(n)]


def write_transcript(video, words, language="fr"):
    segs = [{"start": words[i]["s"], "end": words[min(i + 9, len(words) - 1)]["e"],
             "text": " ".join(w["w"].strip() for w in words[i:i + 10])} for i in range(0, len(words), 10)]
    put_json(transcript_key(video.id), {"language": language, "duration": 100.0, "segments": segs, "words": words})


def moment(start, end, score=8, flags=()):
    return {"start": start, "end": end, "score": score, "hook": "h", "reason": "r", "title_idea": "t",
            "flags": list(flags)}


def cand(start, end, score=8, flags=()):
    return Candidate(start, end, score, "h", "r", "t", list(flags))


def test_format_transcript():
    assert format_transcript([{"start": 1.0, "end": 2.5, "text": "Salut"}]) == "[1.0-2.5] Salut"


def test_chunk_segments_long_video():
    segs = [{"start": t, "end": t + 10, "text": "x"} for t in range(0, 10800, 10)]  # 3 h
    chunks = chunk_segments(segs)
    assert len(chunks) == 5
    for c in chunks:
        assert c[-1]["start"] - c[0]["start"] < 2400
    for a, b in zip(chunks, chunks[1:]):
        assert b[0]["start"] <= a[-1]["start"] - 110  # ~2 min de recouvrement
    assert {s["start"] for c in chunks for s in c} == {s["start"] for s in segs}


def test_chunk_segments_short_video_is_one_chunk():
    segs = [{"start": 0, "end": 5, "text": "a"}, {"start": 5, "end": 9, "text": "b"}]
    assert chunk_segments(segs) == [segs]
    assert chunk_segments([]) == []


def test_snap_bounds():
    words = make_words()
    assert snap_bounds(words, 10.1, 45.3) == (20, 90)  # début du mot 20 (10.0), fin du mot 90 (45.4)
    assert snap_bounds(words, 10.5, 45.4) == (21, 90)
    sparse = [{"w": " a", "s": 0.0, "e": 0.4, "p": 1}, {"w": " b", "s": 5.0, "e": 5.4, "p": 1},
              {"w": " c", "s": 30.0, "e": 30.4, "p": 1}]
    assert snap_bounds(sparse, 2.5, 30.4) is None       # début à plus de 0.3 s de tout mot (dans un silence)
    assert snap_bounds(sparse, 5.1, 30.3) == (1, 2)
    assert snap_bounds(words, 45.0, 10.0) is None       # fin avant début
    assert snap_bounds(words, 500.0, 520.0) is None     # au-delà de la vidéo


def test_overlap_ratio():
    assert overlap_ratio(0, 10, 5, 30) == 0.5
    assert overlap_ratio(0, 10, 20, 30) == 0


def test_retain_keeps_every_good_moment():
    rules = ProfileRules(min_duration_s=20, max_duration_s=90, min_score=7)
    cs = [cand(0, 30, 9), cand(40, 50, 9), cand(60, 100, 6), cand(100, 140, 8, ["sponsor"]),
          cand(150, 190, 8), cand(200, 240, 7.5)] + [cand(300 + 50 * i, 340 + 50 * i, 8) for i in range(12)]
    kept = retain(cs, rules)
    assert len(kept) == 15                           # plus de plafond : 3 + 12 moments au-dessus du seuil
    assert [c.rejection for c in cs[:6]] == [None, "duration", "score", "flag", None, None]
    assert not any(c.rejection == "cap" for c in cs)


def test_old_rules_with_max_clips_are_ignored():
    rules = ProfileRules(**{"min_score": 7, "max_clips": 2})     # ligne profile.rules synchronisée avant D3
    assert not hasattr(rules, "max_clips")
    assert len(retain([cand(0, 30), cand(40, 70), cand(80, 110)], rules)) == 3


def test_overlapping_duplicates_are_dropped():
    cs = [cand(100, 140, 8), cand(101, 141, 8.5)]  # le même moment vu dans deux fenêtres
    kept = retain(cs, ProfileRules())
    assert len(kept) == 1 and kept[0].score == 8.5 and cs[0].rejection == "overlap"


def run(session, video, brain):
    t = enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()  # comme le worker : la tâche est validée avant le handler (FK du journal brain_call)
    select_moments(session, t, brain=brain)


def test_select_creates_moments_and_clips(session, video, data_dir):
    write_transcript(video, make_words())
    brain = FakeBrain([{"moments": [moment(10.1, 45.3, 9), moment(50.0, 80.4, 5)]}])
    run(session, video, brain)
    moments = session.query(Moment).order_by(Moment.start_s).all()
    assert [(m.selected, m.rejection_reason) for m in moments] == [(True, None), (False, "score")]
    assert moments[0].prompt_version == "select/v5"
    clip = session.query(Clip).one()
    assert (clip.start_s, clip.end_s, clip.state) == (10.0, 45.4, "analyzing")
    assert session.query(BrainCall).count() == 1
    assert "m20" in brain.prompts[0] and "fr" in brain.prompts[0]
    assert "$max_candidates" not in brain.prompts[0] and "au plus" not in brain.prompts[0]


def test_select_without_words_gives_no_clips(session, video, data_dir):
    put_json(transcript_key(video.id), {"language": "en", "duration": 30.0, "segments": [], "words": []})
    brain = FakeBrain([])
    run(session, video, brain)
    assert video.state == VideoState.NO_CLIPS and brain.prompts == []


def test_no_selected_moment_gives_no_clips(session, video, data_dir):
    write_transcript(video, make_words())
    run(session, video, FakeBrain([{"moments": [moment(10.1, 45.3, 3)]}]))
    assert video.state == VideoState.NO_CLIPS and session.query(Clip).count() == 0


def test_invalid_bounds_are_rejected_not_fatal(session, video, data_dir):
    write_transcript(video, make_words())
    run(session, video, FakeBrain([{"moments": [moment(45.0, 10.0), moment(500, 530), moment(10.1, 45.3)]}]))
    reasons = sorted(str(m.rejection_reason) for m in session.query(Moment))
    assert reasons == ["None", "bounds_not_on_words", "bounds_not_on_words"]
    assert session.query(Clip).count() == 1


def test_invalid_response_twice_is_permanent(session, video, data_dir):
    write_transcript(video, make_words())
    with pytest.raises(PermanentError):
        run(session, video, FakeBrain([{"oops": 1}, {"oops": 2}]))


def test_one_invalid_moment_is_ignored_without_second_call(session, video, data_dir, caplog):
    write_transcript(video, make_words())
    bad = {"start": 50.0, "end": 80.4, "score": 8}  # hook, reason, title_idea manquants
    brain = FakeBrain([{"moments": [moment(10.1, 45.3, 9), bad]}])
    run(session, video, brain)
    assert len(brain.prompts) == 1 and session.query(BrainCall).count() == 1
    assert [(m.start_s, m.selected) for m in session.query(Moment)] == [(10.0, True)]
    assert session.query(Clip).count() == 1
    assert "moment invalide" in caplog.text


def test_out_of_range_score_is_clamped(session, video, data_dir):
    write_transcript(video, make_words())
    brain = FakeBrain([{"moments": [moment(10.1, 45.3, 11), moment(50.0, 80.4, -2)]}])
    run(session, video, brain)
    scores = [m.score for m in session.query(Moment).order_by(Moment.start_s)]
    assert scores == [10, 0] and len(brain.prompts) == 1


def test_brain_is_asked_for_the_full_moment_schema(session, video, data_dir):
    class SchemaBrain(FakeBrain):
        def complete_json(self, prompt, schema):
            self.schema = schema
            return super().complete_json(prompt, schema)

    write_transcript(video, make_words())
    brain = SchemaBrain([{"moments": [moment(10.1, 45.3, 9)]}])
    run(session, video, brain)
    assert "MomentOut" in json.dumps(brain.schema) and "title_idea" in json.dumps(brain.schema)


def test_profile_brief_reaches_the_brain(session, video, data_dir):
    write_transcript(video, make_words())
    video.profile.rules = {**video.profile.rules, "brief": "Moments contemplatifs, voix posée."}
    brain = FakeBrain([{"moments": []}])
    run(session, video, brain)
    assert "Consignes de ce compte" in brain.prompts[0] and "Moments contemplatifs, voix posée." in brain.prompts[0]


def test_no_brief_no_extra_section(session, video, data_dir):
    write_transcript(video, make_words())
    brain = FakeBrain([{"moments": []}])
    run(session, video, brain)
    assert "Consignes de ce compte" not in brain.prompts[0] and "$brief" not in brain.prompts[0]


def test_short_source_keeps_best_moment_even_below_threshold():
    rules = ProfileRules(min_score=5, max_duration_s=90)
    cs = [cand(2, 27, 4), cand(0, 20, 2)]
    kept = retain(cs, rules, short_source=True)
    assert [(c.start, c.end, c.score) for c in kept] == [(2, 27, 4)]          # ses bornes, pas la vidéo entière
    assert retain([cand(2, 27, 4)], rules) == []                                # source longue : seuil appliqué


def test_short_source_keeps_the_whole_clip_and_passage_keeps_its_moment():
    from clipfactory.config import ProfileRules
    from clipfactory.pipeline.select import Candidate, cover
    rules = ProfileRules(min_duration_s=10, max_duration_s=90)
    late = Candidate(13.8, 29.5, 6, "h", "r", "Requin")             # Opus : début à la première phrase
    out = cover([late], [late], 30.0, rules)
    assert [(c.start, c.end, c.title_idea) for c in out] == [(0.0, 30.0, "Requin")]   # les kills muets du début restent
    talk = Candidate(60, 100, 7, "h", "r", "Kill")
    out = cover([talk], [talk], 130.0, rules, focus=(45.0, 85.0))   # moment détecté 45–85 s dans le passage
    assert [(c.start, c.end) for c in out] == [(45.0, 100.0)]
    assert [(c.start, c.end) for c in cover([], [], 130.0, rules, focus=(45.0, 85.0), fallback_title="M")] == [(45.0, 85.0)]


def sentences(*texts, gap=0.1):
    """Mots de 0,4 s, une phrase par texte, enchaînés sans silence."""
    words, t = [], 0.0
    for text in texts:
        for w in text.split():
            words.append({"w": " " + w, "s": round(t, 2), "e": round(t + 0.4, 2), "p": 0.9})
            t += 0.4 + gap
    return words


def test_sentence_bounds_widen_to_whole_sentences():
    from clipfactory.pipeline.select import sentence_bounds
    w = sentences("un deux trois quatre.", "cinq six sept huit.", "neuf dix onze douze.")   # 4 mots = 2 s par phrase
    assert sentence_bounds(w, 2.6, 4.6) == (2.0, 5.9)          # début et fin en pleine phrase : la phrase entière
    assert sentence_bounds(w, 2.0, 3.9) == (2.0, 3.9)          # déjà calé : rien ne bouge
    silent = [{"w": " go.", "s": 50.0, "e": 50.4, "p": 0.9}]
    assert sentence_bounds(silent, 10.0, 60.0) == (10.0, 60.0)  # bornes dans le silence (action muette) : intactes


def test_passage_keeps_the_ai_moment_below_the_profile_threshold():
    from clipfactory.pipeline.select import cover
    rules = ProfileRules(min_score=7, min_duration_s=1, max_duration_s=90)
    low = cand(2.0, 5.9, 6.2)
    retain([low], rules)
    assert low.rejection == "score"
    w = sentences("un deux trois quatre.", "cinq six sept huit.", "neuf dix onze douze.")
    out = cover([], [low], 6.0, rules, focus=(2.5, 4.0), words=w)
    assert [(c.start, c.end, c.score) for c in out] == [(2.0, 5.9, 6.2)]   # l'utilisateur a choisi ce passage


def test_passage_fallback_is_cut_on_sentences_and_long_enough():
    from clipfactory.pipeline.select import cover
    rules = ProfileRules(min_duration_s=3, max_duration_s=90)
    w = sentences("un deux trois quatre.", "cinq six sept huit.", "neuf dix onze douze.")
    out = cover([], [], 6.0, rules, focus=(2.6, 3.4), fallback_title="M")
    assert out[0].reason == "moment choisi"
    assert (out[0].start, out[0].end) == (2.6, 3.4)            # sans mots : bornes brutes
    out = cover([], [], 6.0, rules, focus=(2.6, 3.4), fallback_title="M", words=w)
    assert (out[0].start, out[0].end) == (2.0, 5.9)            # phrase entière, allongée d'une phrase (≥ 3 s)


def test_passage_skips_a_moment_that_tells_the_neighbour_story():
    from clipfactory.pipeline.select import cover
    rules = ProfileRules(min_score=7, min_duration_s=1, max_duration_s=90)
    both = cand(40.0, 95.0, 8)          # déborde sur le moment détecté du passage voisin (70–95 s)
    own = cand(42.0, 60.0, 6.5)
    out = cover([both], [both, own], 130.0, rules, focus=(45.0, 60.0), siblings=[(70.0, 95.0)])
    assert [(c.start, c.end) for c in out] == [(42.0, 60.0)]
    assert both.rejection == "sibling"


def graded(start, end, **c):
    base = {"hook": 5, "standalone": 5, "payoff": 5, "emotion": 5, "value": 5, "rhythm": 5}
    return {"start": start, "end": end, "hook": "h", "reason": "r", "title_idea": "t", "flags": [],
            "criteria": {**base, **c}}


def test_select_scores_the_grid_by_video_type(session, video, data_dir):
    video.kind = "podcast"
    write_transcript(video, make_words())
    take = dict(hook=8, standalone=7, payoff=7, emotion=3, value=8, rhythm=7)        # avis tranché chiffré
    brain = FakeBrain([{"moments": [graded(10.1, 45.3, **take), graded(50.0, 80.4)]}])
    run(session, video, brain)
    best, flat = session.query(Moment).order_by(Moment.start_s).all()
    assert best.score == 8.08 and best.criteria["kind"] == "podcast"      # brut 70,5 → affiché 80,75
    assert best.criteria["badges"] == ["value", "hook", "payoff"]
    assert (best.selected, flat.selected, flat.rejection_reason) == (True, False, "score")   # 5,0 < 7 du profil
    assert "podcast" in brain.prompts[0]


def test_passage_without_a_fitting_ai_moment_keeps_the_proposal_note(session, video, data_dir):
    from clipfactory.db.models import Video
    parent = Video(url="https://x.y/v", title="P", profile_id=video.profile_id, kind="podcast")
    session.add(parent)
    session.flush()
    grid = {"kind": "podcast", "criteria": {}, "badges": ["value"]}
    session.add(Moment(video_id=parent.id, start_s=1045.0, end_s=1060.0, score=8.2, hook="", reason="r",
                       title_idea="Le chiffre", flags=[], selected=False, prompt_version="propose/v2", proposal=True,
                       criteria=grid))
    video.parent_id, video.passage, video.kind = parent.id, True, "podcast"
    video.range_start_s, video.focus_start_s, video.focus_end_s = 1000.0, 1045.0, 1060.0
    video.duration_s = 100.0
    write_transcript(video, make_words())
    run(session, video, FakeBrain([{"moments": []}]))
    m = session.query(Moment).filter_by(video_id=video.id, selected=True).one()
    assert (m.reason, m.score, m.criteria) == ("moment choisi", 8.2, grid)


def test_passage_clip_always_covers_the_kill_series(session, video, data_dir):
    from clipfactory.db.models import Video
    parent = Video(url="https://x.y/v", title="P", profile_id=video.profile_id, kind="gaming")
    session.add(parent)
    session.flush()
    # doublé lu à 1060 s dans la vidéo d'origine (60 s dans le passage), sans un mot autour
    session.add(Moment(video_id=parent.id, start_s=1045.0, end_s=1075.0, score=9.0, hook="", reason="r",
                       title_idea="Doublé", flags=[], selected=False, prompt_version="propose/v2", proposal=True,
                       criteria={"kind": "gaming", "criteria": {}, "badges": []},
                       sources=[{"t": 1060.0, "kind": "game", "strength": 0.9, "detail": "doublé", "span": 6.0}]))
    video.parent_id, video.passage, video.kind = parent.id, True, "gaming"
    video.range_start_s, video.focus_start_s, video.focus_end_s, video.duration_s = 1000.0, 1045.0, 1075.0, 100.0
    write_transcript(video, make_words())
    talk = graded(66.0, 90.0, emotion=8)             # l'IA choisit la parole d'après, sans le doublé
    run(session, video, FakeBrain([{"moments": [talk]}]))
    clip = session.query(Clip).one()
    assert clip.start_s <= 60 - 4 and clip.end_s >= 60 + 6 + 3     # toute la série, avec ses marges
    m = session.query(Moment).filter_by(video_id=video.id, selected=True).one()
    assert m.score >= 7.5                                            # série de kills : note plancher


def owned_direct(session, video, reserved, pack=5):
    """Vidéo montée directement : `reserved` clips réservés (1 par tranche de 2 min 30) sur un pack de `pack` clips."""
    from clipfactory import credits
    from clipfactory.db.models import AppUser
    u = AppUser(email="direct@ex.fr", password_hash="x", username="direct")
    session.add(u)
    session.flush()
    video.owner_id, video.credits_reserved = u.id, reserved
    credits.grant_pack(session, u.id, credits.Quota(clips=pack), "cs_direct")
    credits.reserve(session, u, video, reserved)
    session.commit()
    return u


def test_direct_video_keeps_at_most_its_reserved_clips(session, video, data_dir):
    from clipfactory import credits
    write_transcript(video, make_words())
    u = owned_direct(session, video, reserved=1)
    run(session, video, FakeBrain([{"moments": [moment(10.1, 45.3, 8), moment(50.0, 80.4, 9)]}]))
    clip = session.query(Clip).one()                                   # le meilleur des deux, un seul réservé
    assert (clip.start_s, clip.end_s) == (50.0, 80.4)
    assert credits.balance(session, u.id) == (0, 4)                    # rien à rendre


def test_direct_video_gives_back_the_clips_it_did_not_get(session, video, data_dir):
    from clipfactory import credits
    write_transcript(video, make_words())
    u = owned_direct(session, video, reserved=3)
    run(session, video, FakeBrain([{"moments": [moment(10.1, 45.3, 9)]}]))
    assert session.query(Clip).count() == 1
    assert credits.balance(session, u.id) == (0, 4)                    # 3 réservés, 1 obtenu : 2 rendus
    run(session, video, FakeBrain([{"moments": [moment(10.1, 45.3, 9)]}]))
    assert credits.balance(session, u.id) == (0, 4)                    # relancée : rien n'est rendu deux fois


def passage_of(session, video, kind="gaming", title_idea="Il détruit sa voiture", hook=""):
    """Passage (vidéo d'origine « Rediff du jour ») du moment proposé à 1045–1060 s."""
    from clipfactory.db.models import Video
    parent = Video(url="https://x.y/v", title="Rediff du jour", profile_id=video.profile_id, kind=kind)
    session.add(parent)
    session.flush()
    session.add(Moment(video_id=parent.id, start_s=1045.0, end_s=1060.0, score=8.2, hook=hook, reason="r",
                       title_idea=title_idea, flags=[], selected=False, prompt_version="propose/v3", proposal=True))
    video.parent_id, video.passage, video.kind, video.title = parent.id, True, kind, "Rediff du jour · 0:17:25"
    video.range_start_s, video.focus_start_s, video.focus_end_s = 1000.0, 1045.0, 1060.0
    video.duration_s = 100.0
    write_transcript(video, make_words())


@pytest.mark.parametrize(("title_idea", "hook", "banner"), [
    ("Il détruit sa voiture", "", "Il détruit sa voiture"),
    ("Moment à 0:17:25", "Mais non !", "Mais non !"),
    ("Moment à 0:17:25", "", ""),                     # rien de mieux : pas de bandeau, jamais le titre du live
])
def test_passage_fallback_title_comes_from_the_proposal_never_the_video(session, video, data_dir, title_idea,
                                                                        hook, banner):
    passage_of(session, video, title_idea=title_idea, hook=hook)
    run(session, video, FakeBrain([{"moments": []}]))
    m = session.query(Moment).filter_by(video_id=video.id, selected=True).one()
    assert m.title_idea == banner


def test_gaming_clip_never_longer_than_the_kind_maximum(session, video, data_dir):
    passage_of(session, video)                         # profil : 90 s au plus ; gaming : 40 s
    run(session, video, FakeBrain([{"moments": [graded(10.0, 80.4, emotion=9, payoff=9)]}]))
    clip = session.query(Clip).one()
    assert clip.end_s - clip.start_s <= 40


def test_gaming_video_rejects_moments_longer_than_the_kind_maximum(session, video, data_dir):
    video.kind = "gaming"
    write_transcript(video, make_words())
    run(session, video, FakeBrain([{"moments": [graded(10.0, 70.4, emotion=10, payoff=10, hook=10),
                                                graded(75.0, 99.4, emotion=10, payoff=10, hook=10)]}]))
    rows = session.query(Moment).order_by(Moment.start_s).all()
    assert [r.rejection_reason for r in rows] == ["duration", None]


def test_agent_video_keeps_the_streamer_language(session, video, data_dir):
    from types import SimpleNamespace as NS

    from clipfactory.db.models import AgentRun
    from clipfactory.pipeline import transcribe
    run_ = AgentRun(state="analyzing")
    session.add(run_)
    session.flush()
    video.agent_run_id, video.language = run_.id, "fr"
    transcribe.apply_result(session, NS(video_id=video.id), {"language": "en"})   # PNJ anglais : Whisper se trompe
    assert video.language == "fr"
    write_transcript(video, make_words(), language="en")
    brain = FakeBrain([{"moments": []}])
    run(session, video, brain)
    assert "(langue : fr)" in brain.prompts[0]
    video.agent_run_id = None
    transcribe.apply_result(session, NS(video_id=video.id), {"language": "en"})
    assert video.language == "en"
