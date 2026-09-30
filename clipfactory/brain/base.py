from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class BrainResult:
    data: dict[str, Any]
    model: str
    duration_ms: int
    input_tokens: int | None = None
    output_tokens: int | None = None


class Brain(Protocol):
    backend: str
    model: str

    def complete_json(self, prompt: str, schema: dict[str, Any]) -> BrainResult: ...
