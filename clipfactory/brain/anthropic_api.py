"""Cerveau via l'API Anthropic (clé ANTHROPIC_API_KEY). Sortie structurée par un outil imposé."""
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from clipfactory.brain.base import BrainResult
from clipfactory.errors import BrainError, QuotaExceeded


class AnthropicApiBrain:
    backend = "anthropic_api"

    def __init__(self, model: str, client: Any = None, max_tokens: int = 16000):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.model, self.client, self.max_tokens = model, client, max_tokens

    def complete_json(self, prompt: str, schema: dict[str, Any]) -> BrainResult:
        import anthropic

        t0 = time.monotonic()
        try:
            msg = self.client.messages.create(
                model=self.model, max_tokens=self.max_tokens,
                tools=[{"name": "answer", "description": "Renvoie la réponse structurée.", "input_schema": schema}],
                tool_choice={"type": "tool", "name": "answer"},
                messages=[{"role": "user", "content": prompt}])
        except anthropic.RateLimitError as e:
            raise QuotaExceeded(datetime.now(timezone.utc) + timedelta(minutes=1), str(e)) from e
        except (anthropic.APIConnectionError, anthropic.InternalServerError) as e:
            raise BrainError(str(e)) from e
        block = next((b for b in msg.content if b.type == "tool_use"), None)
        if block is None:
            raise BrainError("aucune sortie structurée dans la réponse")
        return BrainResult(dict(block.input), self.model, int((time.monotonic() - t0) * 1000),
                           msg.usage.input_tokens, msg.usage.output_tokens)
