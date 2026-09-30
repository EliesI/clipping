import json
import subprocess
from datetime import datetime, timedelta, timezone

import pytest

from clipfactory.brain import claude_code
from clipfactory.brain.claude_code import ClaudeCodeBrain, parse_cli_output, parse_quota_reset
from clipfactory.errors import BrainError, QuotaExceeded

NOW = datetime(2026, 9, 30, 12, 0, tzinfo=timezone.utc)


def test_quota_reset_from_epoch():
    until = parse_quota_reset("Claude AI usage limit reached|1790000000", NOW)
    assert until == datetime.fromtimestamp(1790000000, tz=timezone.utc)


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
