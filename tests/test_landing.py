from clipfactory.landing import load_landing


def test_defaults_when_missing(tmp_path):
    l = load_landing(tmp_path)
    assert l.product_name == "ClipFactory" and l.demo_clips == [] and len(l.plans) == 3


def test_invalid_file_falls_back(tmp_path, caplog):
    (tmp_path / "landing.yaml").write_text("demo_clips: pas-une-liste\n")
    assert load_landing(tmp_path).demo_clips == []
    assert "landing.yaml" in caplog.text


def test_reads_file(tmp_path):
    (tmp_path / "landing.yaml").write_text(
        "product_name: Clipz\ndemo_clips: [3, 4]\nplans:\n  - {name: Solo, price_eur: 5, credits: 60}\n")
    l = load_landing(tmp_path)
    assert (l.product_name, l.demo_clips, l.plans[0].credits) == ("Clipz", [3, 4], 60)
