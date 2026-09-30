"""Cerveau par défaut : Claude Code en mode non interactif (`claude -p`) avec l'abonnement de l'utilisateur.

Authentification : variable CLAUDE_CODE_OAUTH_TOKEN (générée par `claude setup-token`), dans .env.
Usage réservé à l'automatisation personnelle ; pour proposer l'outil à des tiers, utiliser AnthropicApiBrain.
"""
import json
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from clipfactory.brain.base import BrainResult
from clipfactory.errors import BrainError, QuotaExceeded

_EPOCH_RE = re.compile(r"limit reached\|(\d{9,})", re.I)
_LIMIT_RE = re.compile(r"(usage|rate) limit|limit reached|out of (extra )?usage", re.I)


def parse_quota_reset(message: str, now: datetime) -> datetime | None:
    if m := _EPOCH_RE.search(message):
        return max(datetime.fromtimestamp(int(m.group(1)), tz=timezone.utc), now + timedelta(seconds=60))
    if _LIMIT_RE.search(message):
        return now + timedelta(hours=1)  # heure de réinitialisation inconnue : on retente dans une heure
    return None


def _extract_json(text: str) -> dict[str, Any]:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise BrainError(f"pas de JSON dans la réponse : {text[:300]}")
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError as e:
        raise BrainError(f"JSON illisible : {e}") from e


def parse_cli_output(stdout: str, stderr: str, returncode: int, now: datetime) -> tuple[dict, dict]:
    try:
        out = json.loads(stdout) if stdout.strip() else None
    except json.JSONDecodeError:
        out = None
    if returncode != 0 or not isinstance(out, dict) or out.get("is_error"):
        message = " ".join(x for x in [(out or {}).get("result") if isinstance(out, dict) else stdout,
                                       stderr] if x).strip()
        if until := parse_quota_reset(message, now):
            raise QuotaExceeded(until, message[:500])
        raise BrainError(message[:2000] or f"claude a quitté avec le code {returncode}")
    data = out.get("structured_output")
    if data is None:
        data = _extract_json(out.get("result") or "")
    return data, out.get("usage") or {}


class ClaudeCodeBrain:
    backend = "claude_code"

    def __init__(self, model: str, timeout_s: int = 900):
        self.model = model
        self.timeout_s = timeout_s

    def command(self, schema: dict[str, Any]) -> list[str]:
        return ["claude", "-p", "--model", self.model, "--output-format", "json",
                "--json-schema", json.dumps(schema), "--tools", ""]

    def complete_json(self, prompt: str, schema: dict[str, Any]) -> BrainResult:
        t0 = time.monotonic()
        try:
            proc = subprocess.run(self.command(schema), input=prompt, capture_output=True, text=True,
                                  timeout=self.timeout_s)
        except subprocess.TimeoutExpired as e:
            raise BrainError(f"claude -p sans réponse après {self.timeout_s} s") from e
        except OSError as e:
            raise BrainError(f"impossible de lancer claude : {e}") from e
        data, usage = parse_cli_output(proc.stdout, proc.stderr, proc.returncode, datetime.now(timezone.utc))
        return BrainResult(data, self.model, int((time.monotonic() - t0) * 1000),
                           usage.get("input_tokens"), usage.get("output_tokens"))
