from types import SimpleNamespace as NS

import pytest
from pydantic import ValidationError

from clipfactory.agent.config import AgentConfig
from clipfactory.agent.select import chunk, moment_limit, next_cursor, pick_moments, pick_window


def m(i, s, e, score):
    return NS(id=i, start_s=s, end_s=e, score=score)


def test_pick_moments_in_span():
    props = [m(1, 0, 30, 9), m(2, 100, 130, 5), m(3, 500, 530, 8)]
    assert pick_moments(props, (90, 200)) == [2]


def test_pick_moments_no_overlap():
    props = [m(1, 100, 130, 9), m(2, 105, 135, 8), m(3, 200, 230, 7)]
    assert pick_moments(props, (0, 300)) == [1, 3]


def test_pick_moments_all_without_threshold():
    props = [m(i, i * 100, i * 100 + 30, score) for i, score in enumerate((9, 0.5, 2, 7, 0, 4, 1, 3, 6, 5))]
    assert sorted(pick_moments(props, (0, 2000))) == list(range(10))


def test_pick_moments_threshold_and_limit_best_first():
    props = [m(i, i * 100, i * 100 + 30, score) for i, score in enumerate((9, 7.4, 8, 7.5, 9.5, 2))]
    assert pick_moments(props, (0, 2000), min_score=7.5) == [4, 0, 2, 3]
    assert pick_moments(props, (0, 2000), min_score=7.5, limit=3) == [4, 0, 2]
    assert pick_moments(props, (0, 2000), min_score=9.9) == []


def test_pick_moments_limit_counts_only_kept_after_overlap():
    props = [m(1, 100, 130, 9), m(2, 105, 135, 8.9), m(3, 500, 530, 8)]
    assert pick_moments(props, (0, 2000), min_score=7.5, limit=2) == [1, 3]


def test_moment_limit_per_chunk_hour():
    assert moment_limit((3600, 7200), 3) == 3
    assert moment_limit((3600, 3600 + 4200), 3) == 4            # dernière tranche rallongée (70 min)
    assert moment_limit((0, 600), 3) == 1                       # jamais zéro
    assert moment_limit((0, float("inf")), 3) == 3              # bornes inconnues : une heure


def test_agent_config_selectivity_defaults():
    cfg = AgentConfig(owner_email="o@clipy.fr", game="GTA", streamers=[])
    assert (cfg.min_score, cfg.max_moments_per_hour) == (7.5, 3)


def test_pick_moments_skips_taken_from_neighbour_chunk():
    taken = [m(90, 3590, 3620, 8)]                     # choisi dans la tranche précédente (chevauchement)
    props = [m(1, 3595, 3625, 9), m(2, 3610, 3640, 6), m(3, 4000, 4030, 5)]
    assert pick_moments(props, (3420, 7020), taken) == [2, 3]   # 2 ne recouvre que 10 s sur 30


def test_chunk_basic_and_span_end():
    assert chunk(3600, 20000, 3600) == (3600, 7200)
    assert chunk(16000, 20000, 3600) == (16000, 20000)            # dernière tranche bornée au passage du jeu


def test_chunk_merges_short_tail():
    assert chunk(3600, 7500, 3600) == (3600, 7500)                # 5 min restantes : rattachées
    assert chunk(3600, 7800, 3600) == (3600, 7200)                # 10 min restantes : tranche suivante


def test_next_cursor_overlap_and_done():
    assert next_cursor(7200, 20000, 180) == 7020
    assert next_cursor(20000, 20000, 180) == 20000


def test_chunks_cover_span_with_overlap():
    cursor, span_end, out = 3600.0, 3600 + 5.5 * 3600, []
    while cursor < span_end:
        a, b = chunk(cursor, span_end, 3600)
        out.append((a, b))
        cursor = next_cursor(b, span_end, 180)
    assert out[0] == (3600, 7200) and out[1][0] == 7200 - 180 and out[-1][1] == span_end
    assert all(b - a >= 600 for a, b in out) and all(a2 < b1 for (_, b1), (a2, _) in zip(out, out[1:]))


def test_config_overlap_shorter_than_chunk():
    with pytest.raises(ValidationError):
        AgentConfig(owner_email="o@clipy.fr", game="GTA", streamers=[], chunk_minutes=3, chunk_overlap_minutes=3)


def test_pick_window_trims_half_overlap_except_vod_edges():
    assert pick_window((7020, 10620), (3600, 20000), 180) == (7110, 10530)
    assert pick_window((3600, 7200), (3600, 20000), 180) == (3600, 7110)
    assert pick_window((16000, 20000), (3600, 20000), 180) == (16090, float("inf"))
    # bornes communes : la fin de l'une est le début de la suivante (curseur = fin − chevauchement)
    assert pick_window((3600, 7200), (3600, 20000), 180)[1] == pick_window((7020, 10620), (3600, 20000), 180)[0]
