"""Zones et incrustations (spec 2026-10-12) : la mise en page automatique peinte en zones est identique à l'ancienne
composition ; zones réglées à la main, source fixe ou automatique, fond noir ; incrustations dans leur plage."""
import numpy as np
import pytest

from clipfactory.montage.model import FramingSegment, Montage, Overlay, ZoneSlot
from clipfactory.pipeline.analyze.plan import ShotPlan
from clipfactory.pipeline.render.frame import (CamLayout, GameLayout, compose, compose_camsplit, compose_game,
                                               cover_rect, crop_single, crop_stack, fit_box, band_background,
                                               paint, paint_overlays, scene)

W, H = 1280, 720


def frame(seed=0):
    return np.random.default_rng(seed).integers(0, 255, (H, W, 3), dtype=np.uint8)


def shot(layout, **extra):
    return ShotPlan(a=0, b=1, layout=[layout], x=[0.4], zoom=[600], sx=[[0.25], [0.75]], sy=[[0.3], [0.35]],
                    size=[0.06, 0.07], box=[0.1, 0.2, 0.7, 0.5], gx=[0.6], **extra)


def old(f, sh, band=0, cam=None, game=None):
    """Ancienne composition (sans zones), recopiée pour la comparaison."""
    if cam is not None:
        return compose_camsplit(f, cam, sh.gx[0])
    if band:
        return np.vstack([band_background(f, 1080, band), old_body(f, sh, 1920 - band, game)])
    return old_body(f, sh, 1920, game)


def old_body(f, sh, out_h, game):
    lay = sh.layout[0]
    if lay == "STACK":
        return crop_stack(f, [x[0] for x in sh.sx], [y[0] for y in sh.sy], sh.size, 0.28, 1080, out_h)[0]
    if lay == "FIT":
        return fit_box(f, sh.box, 1080, out_h)
    if lay == "GAME":
        return compose_game(f, game or GameLayout(), sh.x[0], 1080, out_h)
    return crop_single(f, sh.x[0], sh.zoom[0], 1080, out_h)[0]


@pytest.mark.parametrize("layout", ["S0", "STACK", "FIT", "GAME"])
@pytest.mark.parametrize("band", [0, 240])
def test_automatic_layout_painted_as_zones_is_identical(layout, band):
    f, sh = frame(), shot(layout)
    sc = scene(W, H, sh, 0, 0.28, band=band)
    assert np.array_equal(paint(f, sc, 1080, 1920, band), old(f, sh, band))
    assert np.array_equal(compose(f, sh, 0, 0.28, band=band), old(f, sh, band))


def test_camsplit_painted_as_zones_is_identical():
    f, sh, cam = frame(), shot("S0"), CamLayout((40, 30, 300, 200), cam_h=700)
    sc = scene(W, H, sh, 0, 0.28, cam=cam)
    assert [p.role for p in sc.placements] == ["cam", "game"]
    assert np.array_equal(paint(f, sc, 1080, 1920), old(f, sh, cam=cam))


def test_roles_of_each_layout():
    roles = {lay: [p.role for p in scene(W, H, shot(lay), 0, 0.28).placements] for lay in ["S0", "STACK", "FIT", "GAME"]}
    assert roles == {"S0": ["main"], "STACK": ["p0", "p1"], "FIT": ["image"], "GAME": ["game"]}


def test_split_screen_60_40_keeps_the_people_and_the_proportions():
    f = frame()
    sh = shot("STACK", zones=[[{"role": "p0", "dst": [0, 0, 1080, 1152], "src": None},
                               {"role": "p1", "dst": [0, 1152, 1080, 768], "src": None}]], bg=[None])
    out = compose(f, sh, 0, 0.28)
    assert out.shape == (1920, 1080, 3)
    auto = scene(W, H, shot("STACK"), 0, 0.28).placements
    assert not np.array_equal(out, paint(f, scene(W, H, shot("STACK"), 0, 0.28), 1080, 1920))
    assert auto[0].src != (0, 0, 0, 0)


def test_fixed_source_is_cropped_to_the_destination_format_and_black_background():
    f = np.zeros((H, W, 3), dtype=np.uint8)
    f[100:300, 200:600] = (0, 0, 255)                      # rectangle rouge (BGR) dans la source
    src = [200 / W, 100 / H, 400 / W, 200 / H]
    sh = shot("S0", zones=[[{"role": "main", "dst": [100, 200, 400, 200], "src": src}]], bg=["black"])
    out = compose(f, sh, 0, 0.28)
    assert (out[300, 300] == (0, 0, 255)).all()            # dans la zone : la source choisie
    assert (out[1000, 540] == 0).all()                     # hors des zones : fond noir
    assert cover_rect((0, 0, 400, 200), 1.0) == (100, 0, 200, 200)


def test_zones_removed_leave_the_blurred_background():
    f = frame()
    out = compose(f, shot("S0", zones=[[]], bg=[None]), 0, 0.28)
    assert out.std() > 0 and out.shape == (1920, 1080, 3)


def test_overlay_only_inside_its_time_span():
    f = np.zeros((H, W, 3), dtype=np.uint8)
    f[0:72, 0:128] = (255, 0, 0)
    ov = [{"start": 10.0, "end": 20.0, "src": [0, 0, 0.1, 0.1], "dst": [500, 900, 128, 72]}]
    out = np.zeros((1920, 1080, 3), dtype=np.uint8)
    paint_overlays(out, f, ov, 9.9)
    assert not out.any()
    paint_overlays(out, f, ov, 15.0)
    assert (out[930, 560] == (255, 0, 0)).all() and not out[0:800].any()


def test_model_validates_zones_and_overlays():
    seg = FramingSegment(start=0, end=5, zones=[ZoneSlot(role="cam", dst=[0, 0, 1080, 700])], background="black")
    assert seg.zones[0].src is None
    with pytest.raises(ValueError):
        ZoneSlot(role="main", dst=[0, 0, 2000, 100])
    with pytest.raises(ValueError):
        ZoneSlot(role="main", dst=[0, 0, 100, 100], src=[0.5, 0.5, 0.8, 0.1])
    with pytest.raises(ValueError):
        Overlay(start=0, end=10, src=[0, 0, 0.1, 0.1], dst=[1000, 0, 200, 100])
    m = Montage.model_validate({"trim": {"start": 0, "end": 30}, "style": {"template": "classic"},
                                "overlays": [{"start": 2, "end": 12, "src": [0, 0, 0.2, 0.1],
                                              "dst": [100, 100, 400, 200]}]})
    assert m.overlays[0].dst == [100, 100, 400, 200]


def test_segment_zones_reach_only_its_frames():
    from clipfactory.montage.apply import apply_framing, slice_plan
    from clipfactory.pipeline.analyze.plan import ClipPlan
    n = 50
    plan = ClipPlan(start=100.0, end=105.0, fps=10, fps_str="10/1", src_w=W, src_h=H, frames=n, shots=[
        ShotPlan(a=0, b=n, layout=["S0"] * n, x=[0.5] * n, zoom=[600] * n)])
    seg = FramingSegment(start=101.0, end=102.0, zones=[ZoneSlot(role="main", dst=[0, 0, 1080, 960])],
                         background="black")
    out = apply_framing(plan, [seg])
    sh = out.shots[0]
    assert sh.zones[9] is None and sh.zones[10][0]["dst"] == [0, 0, 1080, 960] and sh.zones[20] is None
    assert sh.bg[10] == "black"
    part = slice_plan(out, 100.5, 101.5)
    assert part.shots[0].zones[5] is not None and part.shots[0].zones[4] is None


def test_overlay_fades_in_and_out():
    from clipfactory.pipeline.render.frame import overlay_alpha
    ov = {"start": 10.0, "end": 14.0, "fade": 1.0}
    assert [overlay_alpha(ov, t) for t in (9.9, 10.0, 10.5, 12.0, 13.5, 14.0)] == [0.0, 0.0, 0.5, 1.0, 0.5, 0.0]
    assert overlay_alpha({"start": 0.0, "end": 1.0, "fade": 3.0}, 0.5) == 1.0    # fondu borné à la moitié


def test_logo_with_transparency_is_blended(tmp_path):
    import cv2
    logo = np.zeros((100, 100, 4), dtype=np.uint8)
    logo[:, :50] = (0, 255, 0, 255)                         # moitié gauche verte opaque, moitié droite transparente
    path = tmp_path / "logo.png"
    cv2.imwrite(str(path), logo)
    out = np.full((1920, 1080, 3), 100, dtype=np.uint8)
    paint_overlays(out, frame(), [{"start": 0, "end": 5, "src": [0, 0, 1, 1], "dst": [0, 0, 200, 200],
                                   "path": str(path), "fade": 0}], 1.0)
    assert (out[100, 50] == (0, 255, 0)).all() and (out[100, 150] == 100).all()


def test_overlay_of_an_imported_image_must_exist():
    from clipfactory.montage.model import check_montage
    m = Montage.model_validate({"trim": {"start": 0, "end": 30}, "style": {"template": "classic"},
                                "overlays": [{"start": 2, "end": 12, "asset": "logo.png", "dst": [100, 100, 200, 200],
                                              "fade": 0.5}]})
    args = dict(clip_start=0, clip_end=30, source_duration=60, stack_spans=[], templates={"classic": {}})
    assert check_montage(m, assets={"logo.png"}, **args) == []
    assert any("logo.png" in e for e in check_montage(m, assets=set(), **args))
