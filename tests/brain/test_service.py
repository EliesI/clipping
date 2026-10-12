from datetime import timedelta

import pytest
from pydantic import BaseModel

from clipfactory.brain.factory import get_brain
from clipfactory.brain.claude_code import ClaudeCodeBrain
from clipfactory.brain.prompts import load_prompt
from clipfactory.brain.service import ask_validated, check_rate
from clipfactory.db.models import BrainCall, TaskKind
from clipfactory.errors import BrainError, PermanentError, QuotaExceeded
from clipfactory.queue import enqueue, utcnow
from clipfactory.settings import Settings
from tests.helpers import FakeBrain


class Answer(BaseModel):
    n: int


def ask(session, task, brain, limit=30):
    return ask_validated(session, task, brain, stage="select", prompt="P", prompt_version="select/v1",
                         model=Answer, limit_per_hour=limit)


def test_valid_answer_is_logged(session, video):
    task = enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()
    assert ask(session, task, FakeBrain([{"n": 3}])).n == 3
    call = session.query(BrainCall).one()
    assert call.ok and call.stage == "select" and call.input_tokens == 100


def test_invalid_answer_is_retried_once_with_the_error(session, video):
    task = enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()
    brain = FakeBrain([{"n": "trois"}, {"n": 3}])
    assert ask(session, task, brain).n == 3
    assert len(brain.prompts) == 2 and "invalide" in brain.prompts[1]


def test_invalid_twice_is_permanent(session, video):
    task = enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()
    with pytest.raises(PermanentError):
        ask(session, task, FakeBrain([{"x": 1}, {"y": 2}]))


def test_rate_limit(session, video):
    old = utcnow() - timedelta(minutes=50)
    for _ in range(2):
        session.add(BrainCall(stage="select", backend="fake", model="m", prompt_version="v", duration_ms=1,
                              ok=True, created_at=old))
    session.flush()
    with pytest.raises(QuotaExceeded) as e:
        check_rate(session, limit_per_hour=2)
    assert abs((e.value.until - (old + timedelta(hours=1))).total_seconds()) < 1
    check_rate(session, limit_per_hour=3)


def test_rate_limit_zero_waits_without_any_call(session):
    # CF_BRAIN_MAX_CALLS_PER_HOUR=0 (critère 4) : attente d'une heure, pas d'IndexError sans appel récent
    now = utcnow()
    with pytest.raises(QuotaExceeded) as e:
        check_rate(session, limit_per_hour=0, now=now)
    assert e.value.until == now + timedelta(hours=1)


def test_load_prompt_latest_and_explicit(tmp_path):
    d = tmp_path / "select"
    d.mkdir()
    (d / "v1.md").write_text("un")
    (d / "v2.md").write_text("deux")
    (d / "v10.md").write_text("dix")
    assert load_prompt("select", prompts_dir=tmp_path) == ("dix", "select/v10")
    assert load_prompt("select", "v2", prompts_dir=tmp_path) == ("deux", "select/v2")


def test_factory():
    assert isinstance(get_brain(Settings(_env_file=None)), ClaudeCodeBrain)


def test_factory_per_stage(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    st = Settings(_env_file=None, brain_backend="anthropic_api", brain_model_metadata="claude-haiku-5-5",
                  brain_effort_select="low")
    meta, sel, prop = get_brain(st, "metadata"), get_brain(st, "select"), get_brain(st, "propose")
    assert (meta.model, meta.effort) == ("claude-haiku-5-5", None)
    assert (sel.model, sel.effort) == ("claude-opus-5-5", "low")
    assert (prop.model, prop.effort) == ("claude-opus-5-5", None)


def test_calls_survive_handler_rollback(session, sf, video):
    task = enqueue(session, TaskKind.SELECT, video_id=video.id)
    session.commit()
    brain = FakeBrain([{"n": "trois"}, BrainError("panne")])
    with pytest.raises(BrainError):
        ask(session, task, brain)
    session.rollback()
    with sf() as fresh:
        rows = fresh.query(BrainCall).order_by(BrainCall.id).all()
        assert [r.ok for r in rows] == [True, False]
        assert "panne" in rows[1].error
        with pytest.raises(QuotaExceeded):
            check_rate(fresh, limit_per_hour=2)
