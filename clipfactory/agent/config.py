"""Réglages de l'agent du compte Clipy.fr (config/agent.yaml)."""
from pathlib import Path

import yaml
from pydantic import BaseModel, Field

from clipfactory.settings import get_settings


class AgentConfigError(Exception):
    """Réglage ou donnée de base manquant pour lancer l'agent."""


class Streamer(BaseModel):
    login: str
    lang: str
    youtube: str | None = None    # onglet « Vidéos » d'une chaîne de rediffusions : remplace Twitch (rediffs abonnés)


class AgentConfig(BaseModel):
    owner_email: str
    game: str
    streamers: list[Streamer]
    vods_per_streamer: int = 2
    moments_per_vod: int = 3
    clips_per_run: int = 8
    spares: int = 2
    slots: list[str] = Field(min_length=1)    # vide : aucun créneau, select.slots ne finirait jamais
    timezone: str = "Europe/Paris"
    deadline: str = "11:00"
    first_window_days: int = 3
    exclude_titles: list[str] = []    # chaînes YouTube : titre contenant l'un d'eux (casse ignorée) écarté
    min_span_s: float = 600     # passage du jeu plus court : rediffusion ignorée


def load(config_dir: Path | None = None) -> AgentConfig:
    path = (config_dir or get_settings().config_dir) / "agent.yaml"
    return AgentConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
