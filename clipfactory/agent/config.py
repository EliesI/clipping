"""Réglages de l'agent du compte Clipy.fr (config/agent.yaml)."""
from pathlib import Path

import yaml
from pydantic import BaseModel, Field, model_validator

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
    vods_per_streamer: int = 2          # nouvelles rediffusions retenues par chaîne et par passe
    chunk_minutes: float = Field(60, gt=0)          # rediffusion analysée par tranches de cette durée
    chunk_overlap_minutes: float = Field(3, ge=0)   # chevauchement : un moment à cheval sur la coupe est repris
    parallel_chunks: int = Field(2, ge=1)           # tranches en attente ou en cours en même temps
    min_pass_hours: float = 8           # si `deadline` : échéance au prochain `deadline` au moins ce délai après
    max_vod_age_days: float = 7         # rediffusion publiée depuis plus longtemps : abandonnée
    timezone: str = "Europe/Paris"
    deadline: str | None = None         # heure d'échéance ("11:00") ; aucune par défaut : passe arrêtée à la main
    exclude_titles: list[str] = []    # chaînes YouTube : titre contenant l'un d'eux (casse ignorée) écarté
    min_span_s: float = 600     # passage du jeu plus court : rediffusion ignorée
    min_score: float = Field(7.5, ge=0, le=10)       # proposition notée moins : jamais clippée
    max_moments_per_hour: float = Field(3, gt=0)     # au plus, par heure de tranche, les meilleures d'abord

    @model_validator(mode="after")
    def _overlap_shorter(self):
        if self.chunk_overlap_minutes >= self.chunk_minutes:     # le curseur n'avancerait jamais
            raise ValueError("chunk_overlap_minutes doit être plus court que chunk_minutes")
        return self


def load(config_dir: Path | None = None) -> AgentConfig:
    path = (config_dir or get_settings().config_dir) / "agent.yaml"
    return AgentConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
