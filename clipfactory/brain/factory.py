from clipfactory.brain.base import Brain
from clipfactory.settings import Settings


def stage_model(settings: Settings, stage: str | None) -> str:
    return (getattr(settings, f"brain_model_{stage}", "") if stage else "") or settings.brain_model


def get_brain(settings: Settings, stage: str | None = None) -> Brain:
    """Cerveau d'une étape (propose, select, metadata) : modèle et effort réglables par étape (voir Settings)."""
    model = stage_model(settings, stage)
    if settings.brain_backend == "anthropic_api":
        from clipfactory.brain.anthropic_api import AnthropicApiBrain
        effort = getattr(settings, f"brain_effort_{stage}", "") if stage else ""
        return AnthropicApiBrain(model, effort=effort or None)
    from clipfactory.brain.claude_code import ClaudeCodeBrain
    return ClaudeCodeBrain(model, settings.brain_timeout_s)
