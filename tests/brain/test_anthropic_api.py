from types import SimpleNamespace

import anthropic
import httpx
import pytest

from clipfactory.brain.anthropic_api import AnthropicApiBrain
from clipfactory.errors import QuotaExceeded


class FakeStream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self.message


class FakeMessages:
    def __init__(self):
        self.kwargs = None

    def stream(self, **kwargs):
        self.kwargs = kwargs
        return FakeStream(SimpleNamespace(
            content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text='{"moments": []}')],
            stop_reason="end_turn", usage=SimpleNamespace(input_tokens=11, output_tokens=7)))


def test_structured_output_without_forced_tool():
    client = SimpleNamespace(messages=FakeMessages())
    schema = {"type": "object", "properties": {"score": {"type": "number", "minimum": 0, "maximum": 10},
                                               "items": {"type": "array", "items": {"$ref": "#/$defs/M"}}},
              "$defs": {"M": {"type": "object", "properties": {"t": {"type": "string", "maxLength": 9}}}}}
    r = AnthropicApiBrain("claude-opus-5-5", client=client).complete_json("p", schema)
    assert r.data == {"moments": []} and (r.input_tokens, r.output_tokens) == (11, 7)
    kw = client.messages.kwargs
    assert "tool_choice" not in kw and "tools" not in kw                 # refusé par Claude Opus 5.5
    assert kw["max_tokens"] == 64000                                     # réflexion comprise : longues réponses
    sent = kw["output_config"]["format"]
    assert sent["type"] == "json_schema"
    s = sent["schema"]
    assert s["additionalProperties"] is False and s["required"] == ["score", "items"]
    assert s["properties"]["score"] == {"type": "number"}               # bornes retirées (revalidées par pydantic)
    assert s["$defs"]["M"]["additionalProperties"] is False and s["$defs"]["M"]["properties"]["t"] == {"type": "string"}



def test_effort_sent_only_when_set():
    client = SimpleNamespace(messages=FakeMessages())
    AnthropicApiBrain("claude-opus-5-5", client=client).complete_json("p", {})
    assert "effort" not in client.messages.kwargs["output_config"]          # défaut du modèle
    AnthropicApiBrain("claude-opus-5-5", client=client, effort="low").complete_json("p", {})
    assert client.messages.kwargs["output_config"]["effort"] == "low"

def test_rate_limit_maps_to_quota():
    err = anthropic.RateLimitError(
        "rate", response=httpx.Response(429, request=httpx.Request("POST", "https://api.anthropic.com")), body=None)

    class Boom:
        def stream(self, **kw):
            raise err

    with pytest.raises(QuotaExceeded):
        AnthropicApiBrain("m", client=SimpleNamespace(messages=Boom())).complete_json("p", {})
