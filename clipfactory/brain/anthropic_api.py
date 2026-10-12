"""Cerveau via l'API Anthropic (clé ANTHROPIC_API_KEY). Sortie JSON par les sorties structurées
(`output_config.format`) : les modèles récents (Claude Opus 5.5) refusent l'outil imposé (`tool_choice`).

Réponse en streaming, plafond de 64 000 jetons : sur Claude Opus 5.5 la réflexion (toujours active) compte dans le
plafond, et une tranche de stream gaming riche en moments dépassait 16 000 jetons (réponse coupée, `max_tokens`) ; le
streaming évite le délai d'attente HTTP des longues réponses."""
import json
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from clipfactory.brain.base import BrainResult
from clipfactory.errors import BrainError, QuotaExceeded

# Contraintes refusées par les sorties structurées : retirées ici, la réponse est revalidée par le modèle pydantic
_UNSUPPORTED = {"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf", "minLength", "maxLength",
                "pattern", "minItems", "maxItems", "uniqueItems", "default"}


def strict_schema(node: Any) -> Any:
    """Schéma JSON accepté par les sorties structurées : `additionalProperties: false` sur chaque objet, sans les
    contraintes non prises en charge (vérifiées ensuite par la validation pydantic)."""
    if isinstance(node, list):
        return [strict_schema(n) for n in node]
    if not isinstance(node, dict):
        return node
    out = {k: strict_schema(v) for k, v in node.items() if k not in _UNSUPPORTED}
    if out.get("type") == "object" or "properties" in out:
        out["additionalProperties"] = False
        if "properties" in out:
            out["required"] = list(out["properties"])
    return out


class AnthropicApiBrain:
    backend = "anthropic_api"

    def __init__(self, model: str, client: Any = None, max_tokens: int = 64000, effort: str | None = None):
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        self.model, self.client, self.max_tokens, self.effort = model, client, max_tokens, effort

    def complete_json(self, prompt: str, schema: dict[str, Any]) -> BrainResult:
        import anthropic

        t0 = time.monotonic()
        output_config: dict[str, Any] = {"format": {"type": "json_schema", "schema": strict_schema(schema)}}
        if self.effort:
            output_config["effort"] = self.effort
        try:
            with self.client.messages.stream(
                    model=self.model, max_tokens=self.max_tokens, output_config=output_config,
                    messages=[{"role": "user", "content": prompt}]) as stream:
                msg = stream.get_final_message()
        except anthropic.RateLimitError as e:
            raise QuotaExceeded(datetime.now(timezone.utc) + timedelta(minutes=1), str(e)) from e
        except (anthropic.APIConnectionError, anthropic.InternalServerError) as e:
            raise BrainError(str(e)) from e
        if msg.stop_reason in ("refusal", "max_tokens"):
            raise BrainError(f"réponse incomplète du cerveau ({msg.stop_reason})")
        text = next((b.text for b in msg.content if b.type == "text"), None)
        if text is None:
            raise BrainError("aucune sortie structurée dans la réponse")
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise BrainError(f"JSON invalide : {e}") from e
        return BrainResult(data, self.model, int((time.monotonic() - t0) * 1000),
                           msg.usage.input_tokens, msg.usage.output_tokens)
