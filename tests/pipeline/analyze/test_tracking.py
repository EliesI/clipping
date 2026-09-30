import numpy as np

from clipfactory.config import FramingParams
from clipfactory.pipeline.analyze.tracking import Cand, Track, anchors, camera_path, main_people, track_shot


def person(cx, w=0.2, top=0.1, bottom=1.0):
    return [cx - w / 2, top, cx + w / 2, bottom]


def test_anchors_face_body_and_closeup():
    d = {"persons": [person(0.3), person(0.7)], "faces": [[0.3, 0.2, 0.06], [0.5, 0.5, 0.3]]}
    got = anchors(d)
    assert got[0].is_face and (got[0].x, got[0].y) == (0.3, 0.2)
    assert not got[1].is_face and abs(got[1].y - (0.1 + 0.12 * 0.9)) < 1e-9  # tête estimée
    assert got[2].is_face and got[2].x == 0.5                              # gros plan sans corps


def test_one_person_moving_is_one_track():
    dets = [{"persons": [person(0.3 + i * 0.005)], "faces": [[0.3 + i * 0.005, 0.2, 0.06]]} for i in range(30)]
    tracks = track_shot(dets, 0, 30)
    assert len(tracks) == 1 and len(tracks[0].pts) == 30


def test_two_people_and_short_gap():
    dets = []
    for i in range(30):
        persons = [person(0.2)] + ([] if 10 <= i < 15 else [person(0.8)])
        dets.append({"persons": persons, "faces": []})
    tracks = sorted(track_shot(dets, 0, 30), key=Track.mean_x)
    assert len(tracks) == 2 and len(tracks[1].pts) == 25  # la même piste reprend après 5 images manquantes


def track_of(xs, is_face=True, size=0.06):
    return Track(pts={i: Cand(x, 0.2, size, (x - 0.1, 0.1, x + 0.1, 1.0), is_face) for i, x in xs.items()},
                 last=max(xs))


def test_camera_path_ignores_jitter():
    rng = np.random.default_rng(0)
    t = track_of({i: 0.5 + rng.uniform(-0.01, 0.01) for i in range(50)})
    path = camera_path(t, 0, 50, fps=25)
    assert np.ptp(path) < 0.02


def test_camera_path_follows_a_move_and_fills_gaps():
    t = track_of({0: 0.3, 1: 0.3, 2: 0.3, 40: 0.7, 41: 0.7, 42: 0.7, 43: 0.7, 44: 0.7, 45: 0.7, 46: 0.7, 47: 0.7,
                  48: 0.7, 49: 0.7})
    path = camera_path(t, 0, 50, fps=25)
    assert len(path) == 50 and not np.isnan(path).any()
    assert path[0] < 0.35 and path[-1] > 0.6 and np.all(np.diff(path) >= -1e-9)


def test_main_people_prefers_faces_and_drops_small_extras():
    p = FramingParams()
    sara = track_of({i: 0.3 for i in range(50)})
    togi = track_of({i: 0.7 for i in range(50)})
    stranger = track_of({i: 0.9 for i in range(50)}, is_face=False, size=0.2)
    tiny = track_of({i: 0.1 for i in range(50)}, size=0.005)
    got = main_people([stranger, sara, tiny, togi], 50, p)
    assert {id(t) for t in got} == {id(sara), id(togi)}


def test_main_people_falls_back_to_largest_body():
    body = track_of({i: 0.5 for i in range(50)}, is_face=False, size=0.3)
    assert main_people([body], 50, FramingParams()) == [body]
    assert main_people([], 50, FramingParams()) == []


def test_main_people_drops_weak_secondary_face_track():
    main = track_of({i: 0.3 for i in range(50)}, size=0.1)
    weak = track_of({i: 0.7 for i in range(50)}, size=0.02)  # 0.02 < 0.35 × 0.1
    assert main_people([main, weak], 50, FramingParams()) == [main]


def test_camera_path_dead_zone_holds_small_step():
    t = track_of({i: 0.5 if i < 25 else 0.52 for i in range(60)})
    assert np.ptp(camera_path(t, 0, 60, fps=25)) < 0.005


def test_camera_path_dead_zone_follows_large_step_minus_zone():
    t = track_of({i: 0.5 if i < 25 else 0.6 for i in range(60)})
    path = camera_path(t, 0, 60, fps=25)
    assert abs(path[-1] - (0.6 - 0.035)) < 0.005


def test_gap_longer_than_max_lost_starts_new_track():
    dets = [{"persons": [] if 5 <= i < 25 else [person(0.5)], "faces": []} for i in range(40)]
    tracks = track_shot(dets, 0, 40)
    assert sorted(len(t.pts) for t in tracks) == [5, 15]


def test_camera_path_has_no_lag_on_symmetric_step():
    t = track_of({i: 0.3 if i < 50 else 0.7 for i in range(100)})
    path = camera_path(t, 0, 100, fps=25, dead_zone=0.0)
    cross = int(np.argmax(path >= 0.5))
    assert abs(cross - 50) <= 2
