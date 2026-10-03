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
        "demos:\n  - {key: landing/a.mp4, title: A, duration: 12.5}\nplans:\n  - {name: Solo, price_eur: 5, credits: 60}\n")
    l = load_landing(tmp_path)
    assert (l.demos[0].key, l.plans[0].credits) == ("landing/a.mp4", 60)


def test_shipped_plans_carry_their_stripe_key():
    from pathlib import Path
    cfg = load_landing(Path(__file__).resolve().parents[1] / "config")
    assert [p.key for p in cfg.plans] == ["decouverte", "clippeur", "pro"]
    assert [p.key for p in Landing().plans] == ["decouverte", "clippeur", "pro"]


def test_popular_defined_once_in_config():
    from pathlib import Path
    cfg = load_landing(Path(__file__).resolve().parents[1] / "config")
    assert [p.key for p in cfg.plans if p.popular] == ["clippeur"]
    assert [p.key for p in cfg.packs if p.popular] == ["500"]
    assert [p.key for p in Landing().packs if p.popular] == ["500"]
