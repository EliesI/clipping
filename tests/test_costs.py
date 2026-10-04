from pathlib import Path

import pytest

from clipfactory import costs
from clipfactory.db.models import AppUser, BrainCall, Clip, Moment, TaskKind, UsageCost, Video
from clipfactory.queue import enqueue
from clipfactory.settings import get_settings


@pytest.fixture
def rates(tmp_path, monkeypatch):
    (tmp_path / "costs.yaml").write_text(
        "usd_eur: 0.5\nbrain:\n  fake-model: {input_usd_per_mtok: 4.0, output_usd_per_mtok: 20.0}\n")
    monkeypatch.setenv("CF_CONFIG_DIR", str(tmp_path))
    get_settings.cache_clear()
    costs.load_costs.cache_clear()
    yield tmp_path
    get_settings.cache_clear()
    costs.load_costs.cache_clear()


def test_shipped_costs_file_is_valid():
    c = costs.load_costs(Path(__file__).resolve().parents[1] / "config")
    assert c.brain["claude-opus-5-5"].input_usd_per_mtok == 4.0
    assert c.brain["claude-opus-5-5"].output_usd_per_mtok == 20.0


def test_missing_or_broken_file_gives_zero_cost(tmp_path, caplog):
    assert costs.load_costs(tmp_path).brain == {}
    (tmp_path / "costs.yaml").write_text("brain: [pas, un, dictionnaire]")
    costs.load_costs.cache_clear()
    assert costs.load_costs(tmp_path).brain == {}
    assert costs.brain_eur(costs.Costs(), "inconnu", 1000, 1000) == 0.0


def test_brain_eur(rates):
    c = costs.load_costs(rates)
    assert costs.brain_eur(c, "fake-model", 1_000_000, 100_000) == pytest.approx((4.0 + 2.0) * 0.5)
    assert costs.brain_eur(c, "fake-model", None, None) == 0.0


def test_gpu_task_gets_gpu_cost_and_owner(session, profile, rates, monkeypatch):
    monkeypatch.setenv("CF_LOCAL_GPU_EUR_PER_HOUR", "0.64")    # tarif du PC réglé (0 par défaut)
    get_settings.cache_clear()
    u = AppUser(email="a@ex.fr", password_hash="x", username="aaa")
    session.add(u)
    session.flush()
    v = Video(profile_id=profile.id, owner_id=u.id)
    session.add(v)
    session.flush()
    t = enqueue(session, TaskKind.TRANSCRIBE, video_id=v.id)
    row = costs.record_usage(session, t, 3_600_000)              # 1 h de GPU
    assert (row.user_id, row.video_id, row.clip_id, row.kind, row.worker) == (u.id, v.id, None, "transcribe", "local")
    assert row.gpu_eur == pytest.approx(0.64) and row.brain_eur == 0 and row.brain_model is None


def test_clip_task_is_attached_to_its_video(session, video, rates):
    m = Moment(video_id=video.id, start_s=0, end_s=30, score=8, hook="", reason="", title_idea="", flags=[],
               selected=True, prompt_version="v")
    c = Clip(video_id=video.id, moment=m, start_s=0, end_s=30)
    session.add(c)
    session.flush()
    row = costs.record_usage(session, enqueue(session, TaskKind.RENDER, clip_id=c.id), 60_000)
    assert (row.video_id, row.clip_id, row.user_id) == (video.id, c.id, None)


def test_brain_task_sums_every_call_and_has_no_gpu_cost(session, video, rates):
    t = enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()
    for tokens in (1_000_000, 500_000):                           # un appel invalide puis sa relance : deux appels payés
        session.add(BrainCall(task_id=t.id, stage="select", backend="fake", model="fake-model", prompt_version="v",
                              duration_ms=5, input_tokens=tokens, output_tokens=0, ok=True))
    session.flush()
    row = costs.record_usage(session, t, 90_000)
    assert row.gpu_eur == 0                                       # étape du worker io : pas de GPU
    assert (row.brain_model, row.brain_input_tokens, row.brain_output_tokens) == ("fake-model", 1_500_000, 0)
    assert row.brain_eur == pytest.approx(1.5 * 4.0 * 0.5)
    assert session.query(UsageCost).count() == 1


def test_pc_gpu_is_free_by_default(session, video, rates, monkeypatch):
    monkeypatch.delenv("CF_LOCAL_GPU_EUR_PER_HOUR", raising=False)
    get_settings.cache_clear()
    row = costs.record_usage(session, enqueue(session, TaskKind.TRANSCRIBE, video_id=video.id), 3_600_000)
    assert (row.worker, row.gpu_eur, row.billed_ms) == ("local", 0.0, None)


def test_runpod_cost_is_billed_time_times_rate(session, video, rates):
    t = enqueue(session, TaskKind.RENDER, video_id=video.id)
    row = costs.record_usage(session, t, 95_000, worker="runpod", billed_ms=60_000)   # 35 s d'attente non facturées
    assert (row.worker, row.billed_ms, row.duration_ms) == ("runpod", 60_000, 95_000)
    assert row.gpu_eur == pytest.approx(60 * 0.000165)


def test_gpu_cost_rules(rates):
    assert costs.gpu_cost("select", 60_000, "runpod", 60_000) == 0.0        # étape du worker io
    assert costs.gpu_cost("ingest_remote", 60_000, "runpod", 60_000) == 0.0  # téléchargement : non facturé
    assert costs.gpu_cost("qa", 60_000, "runpod", None) == 0.0              # temps facturé inconnu
    assert costs.gpu_cost("qa", 60_000, "local", None) == 0.0
