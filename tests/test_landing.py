from clipfactory.landing import Landing, load_landing


def test_defaults_when_missing(tmp_path):
    l = load_landing(tmp_path)
    assert l.demos == [] and len(l.plans) == 3


def test_invalid_file_falls_back(tmp_path, caplog):
    (tmp_path / "landing.yaml").write_text("demos: pas-une-liste\n")
    assert load_landing(tmp_path).demos == []
    assert "landing.yaml" in caplog.text


def test_reads_file(tmp_path):
    (tmp_path / "landing.yaml").write_text(
        "demos:\n  - {key: landing/a.mp4, title: A, duration: 12.5}\n"
        "plans:\n  - {name: Solo, price_eur: 5, clips: 60, hours: 2.5}\n"
        "packs:\n  - {key: hours_5, price_eur: 5.99, hours: 5}\n")
    l = load_landing(tmp_path)
    assert (l.demos[0].key, l.plans[0].clips, l.plans[0].hours) == ("landing/a.mp4", 60, 2.5)
    assert (l.packs[0].key, l.packs[0].clips, l.packs[0].hours) == ("hours_5", 0, 5)


def test_old_credit_plans_fall_back_to_defaults(tmp_path, caplog):
    (tmp_path / "landing.yaml").write_text("plans:\n  - {name: Solo, price_eur: 5, credits: 60}\n"
                                           "packs:\n  - {key: '500', price_eur: 19, credits: 500}\n")
    assert load_landing(tmp_path) == Landing()
    assert "landing.yaml" in caplog.text


def test_shipped_plans_carry_their_stripe_key():
    from pathlib import Path
    cfg = load_landing(Path(__file__).resolve().parents[1] / "config")
    assert [p.key for p in cfg.plans] == ["decouverte", "clippeur", "pro"]
    assert [p.key for p in Landing().plans] == ["decouverte", "clippeur", "pro"]


def test_popular_defined_once_in_config():
    from pathlib import Path
    cfg = load_landing(Path(__file__).resolve().parents[1] / "config")
    assert [p.key for p in cfg.plans if p.popular] == ["clippeur"]
    assert [p.key for p in cfg.packs if p.popular] == ["clips_20"]
    assert [p.key for p in Landing().packs if p.popular] == ["clips_20"]


def test_shipped_offer_matches_the_defaults():
    from pathlib import Path
    cfg = load_landing(Path(__file__).resolve().parents[1] / "config")
    assert [(p.price_eur, p.hours, p.clips) for p in cfg.plans] == [(10, 4, 30), (29, 10, 70), (59, 20, 145)]
    assert [(p.key, p.price_eur, p.clips, p.hours) for p in cfg.packs] == [("clips_20", 9.99, 20, 0),
                                                                            ("hours_5", 5.99, 0, 5)]
    assert cfg.plans == Landing().plans and cfg.packs == Landing().packs
