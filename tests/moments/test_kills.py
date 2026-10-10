from pathlib import Path

from clipfactory.moments import kills
from clipfactory.moments.kills import (
    CounterCfg,
    FeedCfg,
    counter_steps,
    events,
    feed_kills,
    infer_player,
    kill_peaks,
    load_games,
    log_kills,
)

FEED = FeedCfg(box=(0, 0, 1, 1), killer_max_x=0.25, victim_min_x=0.33, ignore="score|kills?", team_mark=True)


def line(y, killer, victim, mark=0.0):
    return [(killer, 0.05, y, mark), (victim, 0.6, y, 0.0)]


def test_feed_lines_are_read_once_while_displayed():
    rows = [{"t": 0, "feed": line(10, "ZZ LINK", "Preferit", 0.05) + line(30, "SkSwivl", "skunkl")},
            {"t": 2, "feed": line(10, "ZZLINK-", "Preferit", 0.04) + [("SCORE", 0.05, 50, 0.0), ("2 KILLS", 0.6, 50, 0.0)]},
            {"t": 4, "feed": line(10, "ZZ LINK", "kouma", 0.05)}]
    assert feed_kills(rows, FEED) == [(0, "zzlink", "preferit", True), (0, "skswivl", "skunkl", False),
                                      (4, "zzlink", "kouma", True)]


def test_player_is_the_killer_whose_kills_move_his_counter():
    kills_seen = [(100, "zzlink"), (102, "zzlink"), (100, "teammate"), (300, "teammate")]
    steps = [(99, 1), (103, 2), (500, 1)]            # nouvelle partie à 500 s : le compteur repart à 1
    assert infer_player(kills_seen, steps, []) == "zzlink"
    assert infer_player([], [], ["6GoopBeliever7"] * 6 + ["Aznboi"]) == "6goopbeliever7"   # sans compteur : son HUD
    assert infer_player([], [], ["6GoopBeliever7"] * 3) is None


def test_counter_ignores_single_misreads():
    cfg = CounterCfg(box=(0, 0, 1, 1), re=r"^\s*(\d{1,2})(?:\s*kills?)?\s*$")
    rows = [{"t": t, "counter": c} for t, c in [(0, "1"), (2, "1"), (4, "7"), (6, "2"), (8, "2"), (10, "ED")]]
    assert counter_steps(rows, cfg) == [(0, 1), (6, 2)]


def test_series_become_doubles_and_triples():
    peaks = kill_peaks([10, 14, 100, 200, 205, 212])
    assert [(p.t, p.detail, p.kind) for p in peaks] == [(10, "doublé", "game"), (100, "kill", "game"),
                                                         (200, "triplé", "game")]
    assert peaks[0].strength == 0.9 and peaks[1].strength == 0.4 and peaks[2].span == 12


def test_lol_journal_tells_whose_double_it_is():
    cfg = load_games(Path("config"))["lol"]
    rows = [{"t": 176, "log": ["08:56twtyPeng04(Ahri) a tue Dekap(Rell)et reussi un double!"], "counter": "6/1/0"},
            {"t": 178, "log": [], "counter": "6/1/0"},
            {"t": 180, "log": ["09:05Jezu (Kalista)a tueYukino7(Naafiri)etreussi un double!"], "counter": "7/1/0"},
            {"t": 182, "log": [], "counter": "7/1/0"},
            {"t": 386, "log": ["18:36CarlFriedrich(Jhin)a tueOLEGINSEC(Yone)etreussi un triple!"], "counter": "7/1/0"}]
    assert [(t, k, n) for t, k, n in log_kills(rows, cfg.log)] == [(176, "twtypeng04", 2), (180, "jezu", 2),
                                                                     (386, "carlfriedrich", 3)]
    player, peaks = events(rows, cfg)
    assert player == "jezu" and [(p.t, p.detail) for p in peaks] == [(180, "doublé")]   # pas le triplé de Jhin


def test_lol_counter_counts_the_streamer_kills_without_the_journal():
    cfg = load_games(Path("config"))["lol"]
    kda = [(0, "3/1/0"), (2, "3/1/0"), (40, "4/1/0"), (42, "4/1/0"), (46, "6/1/0"), (48, "6/1/0"),
           (60, "/16/1/0"), (62, "16/1/0"), (900, "0/0/0"), (902, "0/0/0"), (910, "1/0/0"), (912, "1/0/0")]
    rows = [{"t": t, "log": [], "counter": c} for t, c in kda]
    player, peaks = events(rows, cfg)   # 3 → 4 → 6 : triplé ; saut à 16 : erreur de lecture ; 0 : nouvelle partie
    assert player == "" and [(p.t, p.detail) for p in peaks] == [(40, "triplé"), (910, "kill")]


def test_delta_force_counts_lines_in_the_player_name_without_reading_victims():
    cfg = load_games(Path("config"))["deltaforce"]
    me = lambda y, text="FemboiSeeker67": [(text, 0.05, y, 0.0)]                      # noqa: E731
    them = lambda y: [("Bosalamhy", 0.05, y, 0.0), ("FemboiSeeker67", 0.6, y, 0.0)]  # noqa: E731 — il meurt
    feeds = [[], me(10), me(10) + me(30, "FamboiSeeker67"), me(10, "Seek") + me(30),   # 3e image : ligne manquée
             me(10) + me(30), [], [], them(10) + me(50, "FemboiSeekerB7-r"), them(10)]
    rows = [{"t": 2.0 * i, "feed": f, "name": "FemboiSeeker67"} for i, f in enumerate(feeds)]
    player, peaks = events(rows, cfg)
    assert player == "femboiseeker67" and [(p.t, p.detail) for p in peaks] == [(2.0, "triplé")]


def test_every_configured_game_is_valid():
    games = load_games(Path("config"))
    assert {"h1z1", "deltaforce", "lol"} <= set(games)
    for g in games.values():
        assert g.feed or g.log, g.name
        assert all(0 <= v <= 1 for v in (g.feed.box if g.feed else g.log.box))


def test_game_is_recognised_from_the_title(tmp_path):
    games = load_games(Path("config"))
    assert kills.detect_game("Ma run H1Z1 du soir", tmp_path / "absent.mp4", games, 0) == "h1z1"
    assert kills.detect_game("I Extracted With 7 AWMs in Delta Force", tmp_path / "absent.mp4", games, 0) == "deltaforce"


def test_twitch_category_wins_over_the_title(tmp_path):
    games = load_games(Path("config"))
    assert kills.detect_game("ZZ ON TOP | TOP 160", tmp_path / "absent.mp4", games, 0, "Z1: Battle Royale") == "h1z1"


def test_cpus_follow_the_container_quota_not_the_physical_machine(monkeypatch, tmp_path):
    real_path = kills.Path

    def fake_path(p):
        return tmp_path / "cpu.max" if str(p) == "/sys/fs/cgroup/cpu.max" else real_path(p)

    monkeypatch.setattr(kills.os, "sched_getaffinity", lambda pid: set(range(64)), raising=False)
    monkeypatch.setattr(kills, "Path", fake_path)
    (tmp_path / "cpu.max").write_text("800000 100000\n")       # 8 cœurs alloués sur une machine de 64
    assert kills.cpus() == 8
    (tmp_path / "cpu.max").write_text("max 100000\n")
    assert kills.cpus() == 64


def test_a_short_range_of_a_twitch_vod_is_read_from_its_own_playlist(monkeypatch):
    seen = []
    monkeypatch.setattr(kills, "hls_slices", lambda url, start, part, count: [("/tmp/part0.m3u8", 6.0)])
    monkeypatch.setattr(kills, "read_video", lambda path, game, start, length, on_progress=None:
                        seen.append((path, start, length)) or [{"t": 0.0}, {"t": 2.0}])
    rows = kills.read_video_parallel("https://cdn/vod/index-dvr.m3u8", None, start_s=4200, length_s=300)
    assert seen == [("/tmp/part0.m3u8", 0.0, 300)]               # lue depuis le début de sa playlist, sans saut
    assert [r["t"] for r in rows] == [6.0, 8.0]                  # temps ramenés au début de la plage


def test_ocr_threads_never_follow_the_physical_machine(monkeypatch):
    monkeypatch.setattr(kills, "cpus", lambda: 8)
    monkeypatch.setattr(kills, "THREADS", -1)                  # processus unique (plage courte)
    assert kills.ocr_threads() == 7
    monkeypatch.setattr(kills, "THREADS", 2)                   # tranche de la lecture parallèle
    assert kills.ocr_threads() == 2
    monkeypatch.setattr(kills, "THREADS", -1)
    monkeypatch.setattr(kills, "cpus", lambda: 64)
    assert kills.ocr_threads() == 8                            # plafonné


def _feed(*lines, y0=10):
    """Lignes du fil : (tueur, victime, surlignage), une ligne tous les 20 px."""
    items = []
    for n, (killer, victim, mark) in enumerate(lines):
        items += [(killer, 0.3, y0 + 20 * n, mark), (victim, 0.75, y0 + 20 * n, 0.0)]
    return items


def test_valorant_player_is_the_highlighted_name_and_each_new_victim_counts():
    cfg = load_games(Path("config"))["valorant"]
    rows = [{"t": 0.0, "feed": _feed(("Theyq", "snowy", 0.009), ("Me", "Jett", 0.022))},
            {"t": 2.0, "feed": _feed(("Theyq", "Brimstone", 0.009), ("Me", "ZTN|alets", 0.022),   # Jett parti, alets
                                     ("Cypher", "Me", 0.0))},
            {"t": 4.0, "feed": _feed(("Me", "ZTN|alets", 0.023))},
            {"t": 30.0, "feed": _feed(("Me", "Sova", 0.02))}]
    player, peaks = events(rows, cfg)
    assert player == "me"
    assert [(p.t, p.detail) for p in peaks] == [(0.0, "doublé"), (30.0, "kill")]   # Jett puis alets : un doublé


def test_cs2_ignores_bots_and_warmup_and_names_an_ace():
    cfg = load_games(Path("config"))["cs2"]
    bots = [{"t": 2.0 * i, "feed": _feed(("ScreaM", f"BOT Larry{i}", 0.3))} for i in range(4)]   # entraînement
    warmup = [{"t": 100.0, "paused": True, "feed": _feed(("ScreaM", "kpx", 0.4))}]
    victims = ["kpx", "Toutmahh", "bEssOnNN", "hideko", "m4Rk0"]
    match = [{"t": 200.0 + 4 * i, "feed": _feed(("ScreaM", v, 0.45), ("Syrop_", "aloezs", 0.0))}
             for i, v in enumerate(victims)]
    player, peaks = events(bots + warmup + match, cfg)
    assert player == "scream" and [(p.t, p.detail) for p in peaks] == [(200.0, "ace")]


def test_series_gap_is_set_per_game():
    from clipfactory.moments.kills import kill_peaks
    assert [p.detail for p in kill_peaks([0, 18])] == ["kill", "kill"]                     # 15 s par défaut
    assert [p.detail for p in kill_peaks([0, 18], gap=20)] == ["doublé"]                    # jeux en manches


def test_valorant_social_panel_is_never_a_kill():
    cfg = load_games(Path("config"))["valorant"]
    panel = [("NAME#TAG", 0.2, 5, 0.0), ("Me", 0.3, 40, 0.03), ("Competitive 0-0", 0.3, 50, 0.0)]
    rows = [{"t": 2.0 * i, "feed": _feed(("Me", "Jett", 0.022))} for i in range(3)] + \
        [{"t": 30.0, "feed": panel, "paused": True}, {"t": 32.0, "feed": panel, "paused": True}]
    player, peaks = events(rows, cfg)
    assert player == "me" and [(p.t, p.detail) for p in peaks] == [(0.0, "kill")]


def test_cs2_warmup_seen_once_covers_the_whole_warmup_and_split_bot_names_are_ignored():
    cfg = load_games(Path("config"))["cs2"]
    rows = [{"t": 10.0, "feed": _feed(("ScreaM", "pajeck1", 0.4))},                        # échauffement, bandeau
            {"t": 30.0, "pause": "Warmup 1:30", "paused": True, "warmup": True, "feed": []},
            {"t": 60.0, "pause": "Warmup 1:00", "paused": True, "warmup": True, "feed": []},
            {"t": 90.0, "feed": _feed(("ScreaM", "beni", 0.4))},
            {"t": 200.0, "feed": [("ScreaM", 0.2, 10, 0.4), ("BOT", 0.6, 10, 0.0), ("York", 0.7, 10, 0.0)]},
            {"t": 300.0, "pause": "Match starting in 10...", "feed": []},
            {"t": 400.0, "feed": _feed(("ScreaM", "kpx", 0.45))},
            {"t": 402.0, "feed": _feed(("ScreaM", "kpx", 0.45))},
            {"t": 404.0, "feed": _feed(("ScreaM", "kpx", 0.45))}]
    player, peaks = events(rows, cfg)
    assert player == "scream" and [(p.t, p.detail) for p in peaks] == [(400.0, "kill")]


def test_cs2_assists_are_not_kills_and_team_tags_do_not_hide_the_player():
    cfg = load_games(Path("config"))["cs2"]
    assist = [("aloezs + ScreaM", 0.2, 10, 0.4), ("bEssOnNN", 0.85, 10, 0.0)]          # aloezs tue, ScreaM aide
    rows = [{"t": 2.0 * i, "feed": assist} for i in range(3)]
    rows += [{"t": 50.0 + 2 * i, "feed": _feed(("kpx", "ScreaM", 0.4))} for i in range(3)]          # il meurt
    rows += [{"t": 100.0 + 2 * i, "feed": _feed(("LEGEND | ScreaM", "SHOMACHA", 0.4))} for i in range(3)]
    player, peaks = events(rows, cfg)
    assert player == "scream" and [(p.t, p.detail) for p in peaks] == [(100.0, "kill")]


def test_cs2_team_bar_amounts_never_take_the_killer_place():
    cfg = load_games(Path("config"))["cs2"]
    bar = [("$4450", 0.02, 12, 0.0), ("$1550", 0.1, 13, 0.0), ("100", 0.05, 30, 0.0)]       # bandeau voisin
    rows = [{"t": 2.0 * i, "feed": bar + _feed(("ScreaM", "Toutmahh", 0.45), y0=12)} for i in range(3)]
    player, peaks = events(rows, cfg)
    assert player == "scream" and [(p.t, p.detail) for p in peaks] == [(0.0, "kill")]


def test_cs2_a_lone_warmup_misread_or_a_later_warmup_never_erases_match_kills():
    cfg = load_games(Path("config"))["cs2"]
    rows = [{"t": 100.0 + 2 * i, "feed": _feed(("ScreaM", "kpx", 0.45))} for i in range(3)]                # match
    rows += [{"t": 300.0, "pause": "Warm up", "paused": True, "warmup": True, "feed": []}]                  # isolée
    rows += [{"t": 400.0 + 2 * i, "feed": _feed(("ScreaM", "hideko", 0.45))} for i in range(3)]           # match
    rows += [{"t": 900.0 + 10 * i, "pause": "Warmup 1:00", "paused": True, "warmup": True, "feed": []}
             for i in range(3)]                                                                               # match suivant
    player, peaks = events(rows, cfg)
    assert [p.t for p in peaks] == [100.0, 400.0]


def test_cs2_deathmatch_timer_means_training():
    cfg = load_games(Path("config"))["cs2"]
    rows = [{"t": 2.0 * i, "timer": "29:50", "paused": True, "feed": _feed(("LEGEND | ScreaM", f"x{i}a", 0.4))}
            for i in range(4)]                                                         # serveur de deathmatch
    rows += [{"t": 100.0 + 2 * i, "timer": "1:16", "feed": _feed(("ScreaM", "kpx", 0.45))} for i in range(3)]
    player, peaks = events(rows, cfg)
    assert [p.t for p in peaks] == [100.0]


def test_cs2_flash_assist_is_not_a_kill_even_when_the_killer_name_is_missed():
    cfg = load_games(Path("config"))["cs2"]
    # l'OCR a raté « aloezs + » : ScreaM paraît en tête, mais le fond rouge de la ligne continue à gauche (140 px)
    assist = [("ScreaM", 0.4, 10, 0.45, 140.0), ("bEssOnNN_-", 0.85, 10, 0.0, 0.0)]
    kill = [("ScreaM", 0.5, 30, 0.45, 14.0), ("hideko", 0.85, 30, 0.0, 0.0)]
    rows = [{"t": 2.0 * i, "feed": assist} for i in range(3)] + [{"t": 20.0 + 2 * i, "feed": kill} for i in range(3)]
    player, peaks = events(rows, cfg)
    assert player == "scream" and [(p.t, p.detail) for p in peaks] == [(20.0, "kill")]


def test_cs2_assist_read_as_one_block_is_not_a_kill():
    cfg = load_games(Path("config"))["cs2"]
    assist = [("aloezs ✈ScreaM", 0.3, 10, 0.45), ("bEssOnNN_-", 0.85, 10, 0.0)]
    team = [("LEGEND | ScreaM", 0.3, 30, 0.45), ("hideko", 0.85, 30, 0.0)]
    rows = [{"t": 2.0 * i, "feed": assist} for i in range(3)] + [{"t": 20.0 + 2 * i, "feed": assist + team}
                                                                  for i in range(3)]
    assert [round(t) for t in kills.solo_kills(rows, cfg.feed, "scream")] == [20]


def test_victim_misread_a_few_seconds_later_is_the_same_kill():
    assert kills.same_victim("hideko", "hldoko") and kills.same_victim("ufelukem", "ufakukam")
    assert kills.same_victim("rogerxz666", "rogertzgcs")
    assert not kills.same_victim("adh4rt", "ufakukam") and not kills.same_victim("hideko", "aloezs")
    assert not kills.same_victim("stlki1010", "ufelukem") and not kills.same_victim("m4rko", "toutmahh")


def test_known_victim_seen_again_after_a_reading_gap_is_not_a_new_kill():
    cfg = load_games(Path("config"))["cs2"]
    kill = [("ScreaM", 0.5, 30, 0.45), ("hideko", 0.85, 30, 0.0)]
    rows = [{"t": 0.0, "feed": kill}, {"t": 2.0, "feed": []}, {"t": 4.0, "feed": []}, {"t": 6.0, "feed": kill}]
    assert kills.solo_kills(rows, cfg.feed, "scream") == [0.0]
