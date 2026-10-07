from pathlib import Path

from PIL import Image

import pytest
from clipfactory.config import TemplateConfig, load_templates
from clipfactory.db.models import Clip, ClipState, Moment, Render, TaskKind, Template
from clipfactory.pipeline.analyze.plan import ClipPlan, ShotPlan
from clipfactory.pipeline.qa import (ass_em_scale, boundary_ok, contact_sheet, evaluate, font_file, loudness, norm,
                                     overflowing_groups, qa)
from clipfactory.queue import enqueue
from clipfactory.storage import plan_key, qa_key, render_key, source_key, transcript_key
from tests.helpers import make_test_video, put_json, put_test_video

pytestmark = pytest.mark.video


def test_norm_and_boundary():
    assert norm(" Monstrueux.") == "monstrueux" and norm("Été!") == "ete"
    assert boundary_ok(" Claude", ["claude", "est", "un"])
    assert not boundary_ok(" monstrueux.", ["un", "temps", "monstre"])


def test_boundary_tolerates_one_letter_on_long_words():
    assert boundary_ok(" dépasser", [" c", "'est", " dépassé."])   # homophones : même son, autre orthographe
    assert not boundary_ok(" dépasser", [" dépas"])                # vraie troncature
    assert not boundary_ok(" est", [" et"])                        # mots courts : égalité stricte
    assert not boundary_ok(" monstrueux", [" monstrueuses"])       # deux lettres d'écart


def test_norm_multilingual_and_punctuation():
    assert norm("Привет,") == "привет" and boundary_ok("Привет,", ["привет"])
    assert boundary_ok("こんにちは", ["こんにちは"])
    assert not boundary_ok("...", ["!"])


def test_evaluate_scores_and_blocking():
    score, report = evaluate(True, True, 0.0, [], -14.0, True)
    assert score == 10 and report["blocking"] == []
    score, report = evaluate(True, False, 0.5, ["TROP LONG"], -20.0, True)
    assert score == 0 and report["blocking"] == ["cut_end", "empty_frames", "subtitle_overflow"]
    assert report["checks"]["loudness"] is False


def test_overflow_detection():
    tpl = TemplateConfig()
    ok = [{"w": " salut", "s": 0, "e": 0.5, "p": 1}, {"w": " toi", "s": 0.5, "e": 1, "p": 1}]
    assert overflowing_groups(ok, tpl) == []
    huge = TemplateConfig(size=200, max_chars=60)
    wide = [{"w": " anticonstitutionnellement", "s": 0, "e": 1, "p": 1}]
    assert overflowing_groups(wide, huge) == ["ANTICONSTITUTIONNELLEMENT"]


def test_overflow_uses_libass_font_scale():
    # libass donne à usWinAscent + usWinDescent la hauteur demandée : Montserrat est rendu ~27 % plus petit
    # qu'une taille em PIL. Sur un vrai rendu « classic », ce groupe de 18 caractères occupe ~740 px sur 960.
    assert 0.6 < ass_em_scale(font_file("Montserrat Black")) < 0.8
    tpl = load_templates(Path("/app/config"))["classic"]
    words = [{"w": f" {t}", "s": i, "e": i + 0.5, "p": 1} for i, t in enumerate(["la", "plus", "importante"])]
    assert overflowing_groups(words, tpl) == []


def test_loudness_and_contact_sheet(tmp_path):
    v = make_test_video(tmp_path / "v.mp4", seconds=6, size="1080x1920")
    assert -40 < loudness(v) < 0
    contact_sheet(v, tmp_path / "qa.png")
    img = Image.open(tmp_path / "qa.png")
    assert img.width == 10 * 216 and img.height >= 384


# source : son continu sauf les 0,2 premières et dernières secondes (coupes dans un silence)
QUIET_EDGES = "volume=enable='lt(t,0.2)+gt(t,2.8)':volume=0"


def _prepare_clip(session, video, data_dir, audio_filter=QUIET_EDGES, start=0.0, end=3.0):
    put_test_video(source_key(video.id), data_dir, seconds=3, size="640x360", audio_filter=audio_filter)
    video.language, video.fps_str = "fr", "25/1"
    words = [{"w": " salut", "s": 0.2, "e": 0.8, "p": 1}, {"w": " toi", "s": 2.0, "e": 2.6, "p": 1}]
    put_json(transcript_key(video.id), {"words": words})
    m = Moment(video_id=video.id, start_s=0, end_s=3, score=8, hook="", reason="", title_idea="T", flags=[],
               selected=True, prompt_version="select/v1")
    clip = Clip(video_id=video.id, moment=m, start_s=start, end_s=end)
    session.add(clip)
    session.flush()
    plan = ClipPlan(start=0, end=3, fps=25, fps_str="25/1", src_w=640, src_h=360, frames=75,
                    shots=[ShotPlan(a=0, b=75, layout=["S0"] * 75, x=[0.5] * 75, zoom=[360] * 75)])
    put_json(plan_key(video.id, clip.id), plan.model_dump())
    clip.plan_path = plan_key(video.id, clip.id)
    put_test_video(render_key(video.id, clip.id, "classic"), data_dir, seconds=3, size="1080x1920")
    tpl = session.query(Template).filter_by(name="classic").one()
    session.add(Render(clip_id=clip.id, template_id=tpl.id, path=render_key(video.id, clip.id, "classic"), duration_s=3.0, size_bytes=1))
    session.flush()
    return clip


def test_qa_handler_with_fake_hearing(session, video, data_dir, store):
    clip = _prepare_clip(session, video, data_dir)
    heard = iter([["salut", "toi"], ["salut", "toi"]])
    qa(session, enqueue(session, TaskKind.QA, clip_id=clip.id), hear=lambda audio, lang: next(heard))
    assert clip.state == ClipState.TO_REVIEW and clip.qa_report["blocking"] == []
    assert store.exists(qa_key(video.id, clip.id)) and clip.qa_score >= 9


def _run_qa(session, clip):
    qa(session, enqueue(session, TaskKind.QA, clip_id=clip.id), hear=lambda audio, lang: ["salut", "toi"])
    return clip.qa_report


def test_qa_hearing_mismatch_alone_does_not_reject(session, video, data_dir):
    # retranscription de 3 s sans contexte (« monstre » pour « monstrueux ») : informative seulement
    clip = _prepare_clip(session, video, data_dir)
    heard = iter([["salut", "toi"], ["salut", "quoi"]])
    qa(session, enqueue(session, TaskKind.QA, clip_id=clip.id), hear=lambda audio, lang: next(heard))
    d = clip.qa_report["details"]
    assert clip.state == ClipState.TO_REVIEW and clip.qa_report["blocking"] == []
    assert d["words_match_start"] is True and d["words_match_end"] is False and d["heard_end"] == ["salut", "quoi"]


def test_qa_cut_end_in_silence_is_ok(session, video, data_dir):
    clip = _prepare_clip(session, video, data_dir, audio_filter="volume=enable='lt(t,0.5)+gt(t,2.3)':volume=0",
                            start=0.4, end=2.6)
    report = _run_qa(session, clip)
    d = report["details"]
    assert report["checks"]["cut_end"] and report["checks"]["cut_start"] and report["blocking"] == []
    assert d["edge_db_end"] < d["speech_db"] - 18 and d["edge_db_start"] < d["speech_db"] - 18


def test_qa_rejects_cut_end_in_continuous_sound(session, video, data_dir, store):
    # pause assez longue dans le clip : le bruit de fond mesuré est le silence, pas le son continu
    clip = _prepare_clip(session, video, data_dir, audio_filter="volume=enable='between(t,0.8,1.3)':volume=0",
                               start=0.9, end=2.5)
    report = _run_qa(session, clip)
    assert clip.state == ClipState.TO_REVIEW and report["blocking"] == [] and report["warnings"] == ["cut_end"]  # à revoir, pas en échec
    assert report["checks"]["cut_start"] and clip.qa_score < 9 and store.exists(qa_key(video.id, clip.id))


def test_qa_rejects_cut_start_in_continuous_sound(session, video, data_dir):
    # son continu du début à 2,5 s : un début à 1,0 s tombe en plein son, la fin (2,8 s) dans le silence
    clip = _prepare_clip(session, video, data_dir, audio_filter="volume=enable='gt(t,2.5)':volume=0", start=1.0, end=2.8)
    report = _run_qa(session, clip)
    assert report["warnings"] == ["cut_start"] and report["blocking"] == [] and report["checks"]["cut_end"]


def test_qa_cut_start_in_silence_is_ok(session, video, data_dir):
    clip = _prepare_clip(session, video, data_dir, audio_filter="volume=enable='between(t,0.8,1.2)+gt(t,2.8)':volume=0",
                            start=1.0, end=2.9)
    report = _run_qa(session, clip)
    assert report["checks"]["cut_start"] and report["checks"]["cut_end"] and report["blocking"] == []


def test_qa_silent_clip_cuts_are_ok(session, video, data_dir):
    clip = _prepare_clip(session, video, data_dir, audio_filter="volume=0")
    report = _run_qa(session, clip)
    assert report["checks"]["cut_start"] and report["checks"]["cut_end"]
    assert report["details"]["speech_db"] < -60


def test_evaluate_no_words_blocks_alone():
    score, report = evaluate(True, True, 0.0, [], -14.0, True, has_words=False)
    assert report["blocking"] == ["no_words"] and report["checks"]["cut_start"] is True and score == 0


def test_qa_handler_rejects_without_words(session, video, data_dir):
    clip = _prepare_clip(session, video, data_dir)
    put_json(transcript_key(video.id), {"words": []})
    calls = []
    qa(session, enqueue(session, TaskKind.QA, clip_id=clip.id), hear=lambda audio, lang: calls.append(1) or [])
    assert clip.state == ClipState.AUTO_REJECTED and clip.qa_report["blocking"] == ["no_words"] and calls == []


def test_qa_source_edges_are_not_cuts(session, video, data_dir):
    # son continu partout : début et fin de la source ne sont pas des coupes (rien avant, rien après)
    clip = _prepare_clip(session, video, data_dir, audio_filter=None)
    report = _run_qa(session, clip)
    assert report["checks"]["cut_start"] and report["checks"]["cut_end"] and report["blocking"] == []
    clip.start_s, clip.end_s = 0.5, 2.5  # coupes à l'intérieur de la source, en plein son (pause au milieu)
    put_test_video(source_key(video.id), data_dir, seconds=3, size="640x360",
                   audio_filter="volume=enable='between(t,1.2,1.7)':volume=0")
    report = _run_qa(session, clip)
    assert report["warnings"] == ["cut_end", "cut_start"] and report["blocking"] == []


# parole ~14 dB seulement au-dessus d'un bruit de fond non nul (pièce bruyante) : pauses au niveau du fond
NOISY_ROOM = "volume=enable='lt(t,0.5)+between(t,1.2,1.5)+gt(t,2.3)':volume=0.2"


def test_qa_cut_in_pause_at_noise_floor_is_ok(session, video, data_dir):
    clip = _prepare_clip(session, video, data_dir, audio_filter=NOISY_ROOM, start=0.4, end=2.6)
    report = _run_qa(session, clip)
    d = report["details"]
    assert d["speech_db"] - 18 < d["edge_db_start"] and d["speech_db"] - 18 < d["edge_db_end"]  # 18 dB non atteints
    assert abs(d["edge_db_end"] - d["noise_floor_db"]) < 3
    assert report["checks"]["cut_start"] and report["checks"]["cut_end"] and report["blocking"] == []


def test_qa_cut_in_tone_fails_despite_noise_floor(session, video, data_dir):
    clip = _prepare_clip(session, video, data_dir, audio_filter=NOISY_ROOM, start=0.8, end=2.6)
    report = _run_qa(session, clip)
    assert report["warnings"] == ["cut_start"] and report["blocking"] == [] and report["checks"]["cut_end"]


def test_qa_cut_in_continuous_sound_without_pause_fails(session, video, data_dir):
    # aucune pause : le bruit de fond mesuré vaut le niveau du son, il ne doit pas tout laisser passer
    clip = _prepare_clip(session, video, data_dir, audio_filter=None, start=0.5)
    report = _run_qa(session, clip)
    d = report["details"]
    assert abs(d["noise_floor_db"] - d["speech_db"]) < 3
    assert report["warnings"] == ["cut_start"] and report["blocking"] == [] and report["checks"]["cut_end"]  # fin = fin de la source


def test_overflow_reports_a_title_that_cannot_fit():
    from clipfactory.config import TemplateConfig
    tpl = TemplateConfig()
    assert overflowing_groups([], tpl, title="Quel modèle choisir ?") == []
    long = "Un titre beaucoup trop long pour tenir sur deux lignes même en réduisant la taille du texte"
    assert overflowing_groups([], tpl, title=long)[0].startswith("TITRE : ")


def test_qa_montage_cut_start_is_a_warning_only(session, video, data_dir):
    # clip monté : l'utilisateur a choisi ses bornes, la coupe en plein son est signalée sans rejeter le clip
    from clipfactory.montage.model import Montage
    from clipfactory.montage.store import save_montage
    clip = _prepare_clip(session, video, data_dir, audio_filter="volume=enable='gt(t,2.5)':volume=0", start=1.0, end=2.8)
    save_montage(session, clip.id, Montage.model_validate(
        {"trim": {"start": clip.start_s, "end": clip.end_s}, "style": {"template": "classic"}}), expected_version=0)
    _run_qa(session, clip)
    assert clip.state == "to_review" and clip.qa_report["blocking"] == [] and "cut_start" in clip.qa_report["warnings"]


def _camsplit_profile(session, video):
    tpl = Template(name="gaming", config={"layout": "camsplit", "subtitles": False})
    session.add(tpl)
    session.flush()
    video.profile.template_id = tpl.id
    session.flush()
    session.refresh(video.profile)


def test_qa_warns_when_the_webcam_was_not_found(session, video, data_dir):
    _camsplit_profile(session, video)
    clip = _prepare_clip(session, video, data_dir)
    render_row = session.query(Render).one()
    render_row.template_id = session.query(Template).filter_by(name="gaming").one().id
    session.flush()
    report = _run_qa(session, clip)
    assert "no_webcam" in report["warnings"] and report["blocking"] == []
    assert report["details"]["layout"] == "auto"


def test_qa_camsplit_with_webcam_has_no_warning(session, video, data_dir):
    _camsplit_profile(session, video)
    clip = _prepare_clip(session, video, data_dir)
    session.query(Render).one().template_id = session.query(Template).filter_by(name="gaming").one().id
    video.cam_box = [5, 89, 101, 56]
    session.flush()
    report = _run_qa(session, clip)
    assert "no_webcam" not in report.get("warnings", []) and report["details"]["layout"] == "camsplit"


def test_overflow_ignores_subtitles_when_they_are_off():
    words = [{"w": " anticonstitutionnellement", "s": 0, "e": 1, "p": 1}]
    assert overflowing_groups(words, TemplateConfig(size=200, max_chars=60, subtitles=False)) == []
    assert overflowing_groups(words, TemplateConfig(size=200, max_chars=60)) != []


def test_gaming_clip_without_words_is_kept_for_review(session, video, data_dir):
    video.kind = "gaming"                    # doublé joué sans un mot : signalé, pas rejeté
    clip = _prepare_clip(session, video, data_dir)
    put_json(transcript_key(video.id), {"words": []})
    qa(session, enqueue(session, TaskKind.QA, clip_id=clip.id), hear=lambda audio, lang: [])
    assert clip.state == ClipState.TO_REVIEW and clip.qa_report["blocking"] == []
    assert "no_words" in clip.qa_report["warnings"]
