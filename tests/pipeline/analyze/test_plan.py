from pathlib import Path

import pytest
import numpy as np

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.plan import ClipPlan, analysis_size, build_plan
from clipfactory.pipeline.analyze.screens import content_box
from clipfactory.pipeline.analyze.textzones import text_runs

P = FramingParams()


def gray(n, value=90, h=360, w=640):
    return np.full((n, h, w, 3), value, np.uint8)


def no_ocr(img):
    return []


def person(cx):
    return [cx - 0.1, 0.1, cx + 0.1, 1.0]


def two_people(n):
    return [{"persons": [person(0.2), person(0.8)], "faces": [[0.2, 0.2, 0.06], [0.8, 0.2, 0.06]]}] * n


def plan_for(frames, dets, shots, ocr=no_ocr, src=(1920, 1080)):
    return build_plan(frames, dets, shots, ocr, P, src_w=src[0], src_h=src[1], fps=25.0, fps_str="25/1",
                      start=10.0, end=10.0 + len(frames) / 25)


def test_analysis_size():
    assert analysis_size(1920, 1080) == (640, 360)
    assert analysis_size(1080, 1920) == (360, 640)
    assert analysis_size(1280, 720) == (640, 360)


def test_text_runs_extend_and_merge():
    frames = gray(60)

    def ocr(img):  # texte détecté seulement sur les images 20 et 25 (échantillonnées toutes les 5)
        return [([[0, 10], [100, 10], [100, 40], [0, 40]], "gérer le contexte", 0.95)] if ocr.i in (20, 25) else []

    calls = []

    def wrapped(img):
        ocr.i = len(calls) * P.ocr_step
        calls.append(1)
        return ocr(img)

    runs = text_runs(wrapped, frames, 0, 60, P)
    assert len(runs) == 1 and runs[0][0] == 15 and runs[0][1] == 31
    assert abs(runs[0][2] - (int(360 * P.text_band) + 10) / 360) < 1e-6


def test_low_confidence_or_short_text_is_ignored():
    frames = gray(20)
    junk = [([[0, 0], [5, 0], [5, 5], [0, 5]], "福", 0.99), ([[0, 0], [5, 0], [5, 5], [0, 5]], "hello", 0.5)]
    assert text_runs(lambda img: junk, frames, 0, 20, P) == []


def test_content_box_on_screen_capture():
    frames = gray(10, value=5)
    frames[:, 120:240, 200:440] = 200  # zone utile claire au milieu d'un fond noir
    x0, y0, w, h = content_box(frames, 0, 10)
    assert 0.2 < x0 < 0.32 and 0.25 < y0 < 0.34 and 0.4 <= w < 0.5 and 0.3 < h < 0.5
    assert content_box(gray(10, value=200), 0, 10) is None  # plein cadre : rien à resserrer


def test_build_plan_layouts():
    frames = np.concatenate([gray(40), gray(40, value=5)])
    frames[40:, 120:240, 200:440] = 200
    dets = two_people(40) + [{"persons": [], "faces": []}] * 40
    plan = plan_for(frames, dets, [(0, 40), (40, 80)])
    assert set(plan.shots[0].layout) == {"STACK"} and plan.shots[0].sx is not None
    assert set(plan.shots[1].layout) == {"FIT"} and plan.shots[1].box is not None
    assert plan.seams() == [(0.0, 1.6)]


def test_empty_shot_without_screen_shows_whole_frame():
    # personne à suivre, écran plein cadre : image entière (FIT sans zone), pas un recadrage centré au hasard
    for value in (90, 230):
        plan = plan_for(gray(30, value=value), [{"persons": [], "faces": []}] * 30, [(0, 30)])
        shot = plan.shots[0]
        assert set(shot.layout) == {"FIT"} and shot.box is None and not shot.fallback
        assert plan.fallback_ratio() == 0.0


def test_empty_shot_ignores_burned_text_zoom():
    def ocr(img):
        return [([[0, 20], [300, 20], [300, 60], [0, 60]], "texte incrusté", 0.95)]

    plan = plan_for(gray(30), [{"persons": [], "faces": []}] * 30, [(0, 30)], ocr=ocr)
    shot = plan.shots[0]
    assert set(shot.layout) == {"FIT"} and shot.box is None and set(shot.zoom) == {1080}


def test_text_zoom_on_single_person_shot():
    dets = [{"persons": [person(0.5)], "faces": [[0.5, 0.2, 0.06]]}] * 40

    def ocr(img):
        return [([[0, 20], [300, 20], [300, 60], [0, 60]], "texte incrusté", 0.95)]

    plan = plan_for(gray(40), dets, [(0, 40)], ocr=ocr)
    zoom = plan.shots[0].zoom
    top = (int(360 * P.text_band) + 20) / 360
    assert set(zoom) == {int(min(P.zoom_max_h / 1080, top - 0.05) * 1080) // 2 * 2}


def test_text_zoom_never_cuts_the_tracked_face():
    # visage bas dans l'image (photo punaisée sous un texte incrusté) : le zoom le sortirait du cadre
    dets = [{"persons": [], "faces": [[0.5, 0.8, 0.06]]}] * 40

    def ocr(img):
        return [([[0, 20], [300, 20], [300, 60], [0, 60]], "texte incrusté", 0.95)]

    plan = plan_for(gray(40), dets, [(0, 40)], ocr=ocr)
    assert set(plan.shots[0].zoom) == {1080}


def test_plan_roundtrip_and_locate():
    plan = plan_for(gray(80), two_people(80), [(0, 30), (30, 80)])
    again = ClipPlan.model_validate_json(plan.model_dump_json())
    assert again == plan and again.frames == 80
    shot, k = again.locate(35)
    assert (shot.a, k) == (30, 5)
    assert again.locate(500)[0].a == 30  # au-delà : dernière image du dernier plan


def _ocr_at(hits):
    state = {"n": 0}

    def fn(img):
        i = state["n"] * P.ocr_step
        state["n"] += 1
        return [([[0, 10], [100, 10], [100, 40], [0, 40]], "gérer le contexte", 0.95)] if i in hits else []

    return fn


def test_text_runs_snap_to_shot_edges():
    # texte aux images 10 et 40 sur un plan de 50 : les segments collent au début et à la fin (écart < 8)
    runs = text_runs(_ocr_at({10, 40}), gray(50), 0, 50, P)
    assert [(r[0], r[1]) for r in runs] == [(0, 16), (35, 50)]


def test_text_runs_split_when_gap_is_long():
    runs = text_runs(_ocr_at({20, 45}), gray(80), 0, 80, P)
    assert [(r[0], r[1]) for r in runs] == [(15, 26), (40, 51)]


def _single(n):
    return [{"persons": [person(0.5)], "faces": [[0.5, 0.2, 0.06]]}] * n


def _low_text(img):  # texte très bas : (top - 0.05) dépasse largement le plafond zoom_max_h
    return [([[0, 100], [300, 100], [300, 120], [0, 120]], "texte incrusté", 0.95)]


def test_zoom_cap_scaled_to_source_height():
    for src in [(1280, 720), (3840, 2160), (1920, 1080)]:
        plan = plan_for(gray(40), _single(40), [(0, 40)], ocr=_low_text, src=src)
        expected = int(P.zoom_max_h / 1080 * src[1]) // 2 * 2
        assert set(plan.shots[0].zoom) == {expected}, src


def test_plan_invariants_and_seam_offset():
    frames = np.concatenate([gray(40), gray(40, value=5)])
    frames[40:, 120:240, 200:440] = 200
    dets = two_people(40) + [{"persons": [], "faces": []}] * 40
    plan = plan_for(frames, dets, [(0, 40), (40, 80)])
    for shot in plan.shots:
        assert len(shot.layout) == len(shot.x) == len(shot.zoom) == shot.b - shot.a
    stack = plan.shots[0]
    assert len(stack.sx) == len(stack.sy) == 2 and all(len(v) == 40 for v in stack.sx + stack.sy)
    assert plan.fallback_ratio() == 0.0

    plan = plan_for(gray(80), _single(30) + two_people(50), [(0, 30), (30, 80)])
    assert plan.seams() == [(1.2, 3.2)]


def test_analyze_rejects_missing_video_metadata():
    from types import SimpleNamespace

    from clipfactory.errors import PermanentError
    from clipfactory.pipeline.analyze.handler import analyze

    clip = SimpleNamespace(video=SimpleNamespace(width=None, height=1080, fps=25.0, fps_str="25/1"))
    s = SimpleNamespace(get=lambda model, pk: clip)
    with pytest.raises(PermanentError):
        analyze(s, SimpleNamespace(clip_id=1))


def test_plan_records_face_tops_per_person():
    plan = plan_for(gray(40), two_people(40), [(0, 40)])
    tops = plan.shots[0].tops
    assert len(tops) == 2 and len(tops[0]) == 40
    # visage centré à 0,2, largeur 0,06 de l'image 16:9 → haut ≈ 0,2 - 0,6 × 0,06 × 16/9
    assert tops[0][0] == pytest.approx(0.2 - 0.6 * 0.06 * 1920 / 1080, abs=1e-3)


def _with_feats(dets, feats):
    return [{**d, "feats": feats} for d in dets]


def test_only_speakers_are_framed_and_b_roll_is_shown_whole():
    rng = np.random.default_rng(1)
    host, extra = rng.normal(size=128), rng.normal(size=128)
    refs = np.stack([host / np.linalg.norm(host)])
    # plan 1 : orateur à gauche, figurant à droite → seul l'orateur est cadré (pas d'écran partagé)
    shot1 = _with_feats(two_people(40), [host.tolist(), extra.tolist()])
    # plan 2 : B-roll avec une personne qui n'est pas l'orateur → image entière
    shot2 = _with_feats(_single(40), [extra.tolist()])
    plan = build_plan(gray(80), shot1 + shot2, [(0, 40), (40, 80)], no_ocr, P, src_w=1920, src_h=1080,
                      fps=25.0, fps_str="25/1", start=0.0, end=3.2, speakers=refs)
    assert set(plan.shots[0].layout) == {"S0"} and plan.shots[0].x[0] == pytest.approx(0.2, abs=0.05)
    assert set(plan.shots[1].layout) == {"FIT"} and plan.shots[1].box is None
    # sans filtre (anciens appels) : toute personne est cadrée
    assert plan_for(gray(40), shot2[:40], [(0, 40)]).shots[0].layout[0] == "S0"


def test_game_path_follows_the_player_outside_the_webcam():
    from clipfactory.pipeline.analyze.plan import game_path
    cam = (0.01, 0.25, 0.16, 0.16)                  # webcam normalisée (x, y, w, h)
    streamer = [0.02, 0.27, 0.15, 0.41]             # corps du streamer, dans la webcam
    dets = [{"persons": [streamer, person(0.62)], "faces": [[0.09, 0.32, 0.02]]}] * 50
    gx = game_path(dets, 0, 50, 25.0, cam, P)
    assert len(gx) == 50 and all(abs(v - 0.62) < 0.01 for v in gx)


def test_game_path_without_player_is_centered():
    from clipfactory.pipeline.analyze.plan import game_path
    dets = [{"persons": [], "faces": []}] * 10
    assert game_path(dets, 0, 10, 25.0, (0.01, 0.25, 0.16, 0.16), P) == [0.5] * 10


def test_build_plan_records_game_path_only_with_a_webcam():
    n = 30
    dets = [{"persons": [person(0.3)], "faces": []}] * n
    assert plan_for(gray(n), dets, [(0, n)]).shots[0].gx is None
    plan = build_plan(gray(n), dets, [(0, n)], no_ocr, P, src_w=1920, src_h=1080, fps=25.0, fps_str="25/1",
                      start=0.0, end=n / 25, cam_box=[16, 266, 304, 168])
    assert plan.shots[0].gx == [0.5] * n             # par défaut : zone jeu fixe au centre
    follow = P.model_copy(update={"game_follow": True})
    plan = build_plan(gray(n), dets, [(0, n)], no_ocr, follow, src_w=1920, src_h=1080, fps=25.0, fps_str="25/1",
                      start=0.0, end=n / 25, cam_box=[16, 266, 304, 168])
    assert all(abs(v - 0.3) < 0.01 for v in plan.shots[0].gx)


def test_video_cam_box_detected_only_for_camsplit_and_kept(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from clipfactory.pipeline.analyze import handler
    calls = []
    monkeypatch.setattr(handler, "detect_cam_box", lambda *a: calls.append(a) or [16, 266, 304, 168])

    def video(layout, box=None):
        return SimpleNamespace(id=4, width=1920, height=1080, cam_box=box,
                               profile=SimpleNamespace(template=SimpleNamespace(config={"layout": layout})))
    assert handler.video_cam_box(video("auto"), Path("source.mp4"), 0, 10, tmp_path) is None and calls == []
    v = video("camsplit")
    assert handler.video_cam_box(v, Path("source.mp4"), 2.0, 12.0, tmp_path) == [16, 266, 304, 168] and v.cam_box == [16, 266, 304, 168]
    assert calls[0][1:5] == (2.0, 12.0, 1920, 1080)
    assert handler.video_cam_box(video("camsplit", [1, 2, 3, 4]), Path("source.mp4"), 0, 10, tmp_path) == [1, 2, 3, 4]
    assert len(calls) == 1                     # webcam déjà connue (détectée ou corrigée) : pas de nouvelle recherche


def test_video_without_webcam_is_remembered(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from clipfactory.pipeline.analyze import handler
    calls = []
    monkeypatch.setattr(handler, "detect_cam_box", lambda *a: calls.append(a) and None)
    v = SimpleNamespace(id=4, width=1920, height=1080, cam_box=None,
                        profile=SimpleNamespace(template=SimpleNamespace(config={"layout": "camsplit"})))
    assert handler.video_cam_box(v, Path("source.mp4"), 0, 10, tmp_path) is None and v.cam_box == []   # échec mémorisé
    assert handler.video_cam_box(v, Path("source.mp4"), 10, 20, tmp_path) is None and len(calls) == 1  # pas de nouvelle recherche
    forced = SimpleNamespace(**{**vars(v), "cam_box": []})                         # « sans webcam » forcé
    assert handler.video_cam_box(forced, Path("source.mp4"), 0, 10, tmp_path) is None and len(calls) == 1
