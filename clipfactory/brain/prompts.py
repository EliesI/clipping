"""Prompts versionnés : prompts/<étape>/v<N>.md ; la version est enregistrée sur chaque résultat."""
from pathlib import Path

from clipfactory.settings import get_settings


def load_prompt(stage: str, version: str | None = None, prompts_dir: Path | None = None) -> tuple[str, str]:
    d = (prompts_dir or get_settings().prompts_dir) / stage
    if version is None:
        path = max(d.glob("v*.md"), key=lambda p: int(p.stem[1:]))
    else:
        path = d / f"{version}.md"
    return path.read_text(encoding="utf-8"), f"{stage}/{path.stem}"
