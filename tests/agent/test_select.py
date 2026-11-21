from datetime import datetime, timezone
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

from clipfactory.agent.select import Candidate, final_pick, pick_moments, slots

PARIS = ZoneInfo("Europe/Paris")
TIMES = ["12:00", "17:00", "19:00", "21:00"]


def m(i, s, e, score):
    return NS(id=i, start_s=s, end_s=e, score=score)


def test_pick_moments_in_span():
    props = [m(1, 0, 30, 9), m(2, 100, 130, 5), m(3, 500, 530, 8)]
    assert pick_moments(props, (90, 200), 3) == [2]


def test_pick_moments_no_overlap():
    props = [m(1, 100, 130, 9), m(2, 105, 135, 8), m(3, 200, 230, 7)]
    assert pick_moments(props, (0, 300), 3) == [1, 3]
    assert pick_moments(props, (0, 300), 1) == [1]


def c(i, vod, streamer, score):
    return Candidate(clip_id=i, vod=vod, streamer=streamer, score=score)


def test_final_pick_alternates():
    cands = [c(1, "a", "A", 9), c(2, "b", "A", 8.9), c(3, "c", "B", 8), c(4, "d", "B", 7.9),
             c(5, "e", "C", 7), c(6, "f", "C", 6.9), c(7, "g", "D", 6), c(8, "h", "D", 5.9)]
    out = final_pick(cands, 8, 2)
    assert len(out) == 8
    assert all(a.streamer != b.streamer for a, b in zip(out, out[1:]))


def test_final_pick_max_per_vod():
    cands = [c(1, "v", "A", 9), c(2, "v", "B", 8), c(3, "v", "C", 7)]
    assert [x.clip_id for x in final_pick(cands, 5, 2)] == [1, 2]


def test_final_pick_single_streamer():
    cands = [c(i, f"v{i % 3}", "A", 10 - i) for i in range(5)]
    assert len(final_pick(cands, 8, 2)) == 5


def test_final_pick_fewer_than_n():
    assert len(final_pick([c(1, "a", "A", 1)], 4, 2)) == 1


def test_slots_basic():
    start = datetime(2026, 11, 17, 1, 0, tzinfo=PARIS)  # mardi
    nb = datetime(2026, 11, 17, 11, 0, tzinfo=PARIS)
    out = slots(start, 8, TIMES, "Europe/Paris", nb)
    got = [(d.day, d.hour) for d in out]
    assert got == [(17, 11), (17, 16), (17, 18), (17, 20), (18, 11), (18, 16), (18, 18), (18, 20)]
    assert all(d.utcoffset().total_seconds() == 0 for d in out)


def test_slots_dst():
    start = datetime(2026, 10, 25, 1, 0, tzinfo=PARIS)
    nb = datetime(2026, 10, 25, 0, 0, tzinfo=PARIS)
    out = slots(start, 2, TIMES, "Europe/Paris", nb)
    assert out[0] == datetime(2026, 10, 25, 11, 0, tzinfo=timezone.utc)


def test_slots_skips_past():
    start = datetime(2026, 11, 17, 1, 0, tzinfo=PARIS)
    nb = datetime(2026, 11, 17, 13, 0, tzinfo=PARIS)
    out = slots(start, 1, TIMES, "Europe/Paris", nb)
    assert out[0] == datetime(2026, 11, 17, 16, 0, tzinfo=timezone.utc)


def test_config_refuses_empty_slots():
    import pytest
    from pydantic import ValidationError
    from clipfactory.agent.config import AgentConfig
    with pytest.raises(ValidationError):
        AgentConfig(owner_email="o@clipy.fr", game="GTA", streamers=[], slots=[])
