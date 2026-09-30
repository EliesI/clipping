import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from clipfactory.brain import claude_code
from clipfactory.brain.claude_code import ClaudeCodeBrain, parse_cli_output, parse_quota_reset
from clipfactory.errors import BrainError, QuotaExceeded

NOW = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)


def test_quota_reset_from_epoch():
    future = int((NOW + timedelta(hours=2)).timestamp())
    assert parse_quota_reset(f"Claude AI usage limit reached|{future}", NOW) == NOW + timedelta(hours=2)


def test_quota_reset_generic_message_waits_one_hour():
    assert parse_quota_reset("You've hit your usage limit · resets 3pm", NOW) == NOW + timedelta(hours=1)


def test_no_quota_in_other_errors():
    assert parse_quota_reset("Invalid API key", NOW) is None


def test_parse_structured_output():
    out = json.dumps({"is_error": False, "structured_output": {"moments": []}, "result": "",
                      "usage": {"input_tokens": 10, "output_tokens": 3}})
    assert parse_cli_output(out, "", 0, NOW) == ({"moments": []}, {"input_tokens": 10, "output_tokens": 3})


def test_parse_json_in_text_result():
    out = json.dumps({"is_error": False, "result": "Voici :\n```json\n{\"a\": 1}\n```"})
    assert parse_cli_output(out, "", 0, NOW)[0] == {"a": 1}


def test_usage_limit_raises_quota():
    out = json.dumps({"is_error": True, "result": "Claude AI usage limit reached|1790000000"})
    with pytest.raises(QuotaExceeded) as e:
        parse_cli_output(out, "", 1, NOW)
    assert e.value.until.year == 2026


def test_crash_without_json_is_brain_error():
    with pytest.raises(BrainError, match="boom"):
        parse_cli_output("", "boom", 1, NOW)


def test_complete_json_runs_cli(monkeypatch):
    seen = {}

    def fake_run(cmd, input, capture_output, text, timeout):
        seen["cmd"], seen["input"] = cmd, input
        return subprocess.CompletedProcess(cmd, 0, json.dumps({"is_error": False, "structured_output": {"x": 1}}), "")

    monkeypatch.setattr(claude_code.subprocess, "run", fake_run)
    r = ClaudeCodeBrain("claude-opus-5-5").complete_json("mon prompt", {"type": "object"})
    assert r.data == {"x": 1} and r.model == "claude-opus-5-5"
    assert seen["input"] == "mon prompt"
    assert seen["cmd"][:2] == ["claude", "-p"] and "--json-schema" in seen["cmd"]


def _brain_with_run(monkeypatch, fake_run):
    monkeypatch.setattr(claude_code.subprocess, "run", fake_run)
    return ClaudeCodeBrain("m", timeout_s=5)


def test_command_disables_tools():
    cmd = ClaudeCodeBrain("m").command({"type": "object"})
    i = cmd.index("--tools")
    assert cmd[i + 1] == ""


def test_timeout_is_brain_error(monkeypatch):
    def fake_run(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 5)

    with pytest.raises(BrainError, match="sans réponse"):
        _brain_with_run(monkeypatch, fake_run).complete_json("p", {})


def test_missing_binary_is_brain_error(monkeypatch):
    def fake_run(cmd, **kw):
        raise FileNotFoundError("claude")

    with pytest.raises(BrainError, match="claude"):
        _brain_with_run(monkeypatch, fake_run).complete_json("p", {})


def test_usage_limit_through_complete_json(monkeypatch):
    def fake_run(cmd, **kw):
        out = json.dumps({"is_error": True, "result": "Claude AI usage limit reached|1790000000"})
        return subprocess.CompletedProcess(cmd, 1, out, "")

    with pytest.raises(QuotaExceeded):
        _brain_with_run(monkeypatch, fake_run).complete_json("p", {})


def test_non_json_stdout_with_quota_message():
    with pytest.raises(QuotaExceeded):
        parse_cli_output("You've hit your usage limit", "", 1, NOW)


def test_past_epoch_is_clamped():
    assert parse_quota_reset("limit reached|1000000000", NOW) == NOW + timedelta(seconds=60)
