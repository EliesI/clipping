from types import SimpleNamespace

import anthropic
import httpx
import pytest

from clipfactory.brain.anthropic_api import AnthropicApiBrain
from clipfactory.errors import QuotaExceeded


class FakeMessages:
    def __init__(self):
        self.kwargs = None

    def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(content=[SimpleNamespace(type="tool_use", input={"moments": []})],
                               usage=SimpleNamespace(input_tokens=11, output_tokens=7))


def test_forces_tool_and_returns_input():
    client = SimpleNamespace(messages=FakeMessages())
    r = AnthropicApiBrain("claude-opus-5-5", client=client).complete_json("p", {"type": "object"})
    assert r.data == {"moments": []} and (r.input_tokens, r.output_tokens) == (11, 7)
    assert client.messages.kwargs["tool_choice"] == {"type": "tool", "name": "answer"}
    assert client.messages.kwargs["tools"][0]["input_schema"] == {"type": "object"}


def test_rate_limit_maps_to_quota():
    err = anthropic.RateLimitError(
        "rate", response=httpx.Response(429, request=httpx.Request("POST", "https://api.anthropic.com")), body=None)

    class Boom:
        def create(self, **kw):
            raise err

    with pytest.raises(QuotaExceeded):
        AnthropicApiBrain("m", client=SimpleNamespace(messages=Boom())).complete_json("p", {})
