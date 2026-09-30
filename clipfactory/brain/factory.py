from clipfactory.brain.base import Brain
from clipfactory.settings import Settings


def get_brain(settings: Settings) -> Brain:
    if settings.brain_backend == "anthropic_api":
        from clipfactory.brain.anthropic_api import AnthropicApiBrain
        return AnthropicApiBrain(settings.brain_model)
    from clipfactory.brain.claude_code import ClaudeCodeBrain
    return ClaudeCodeBrain(settings.brain_model, settings.brain_timeout_s)
