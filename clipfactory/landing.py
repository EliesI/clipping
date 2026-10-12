"""Contenu réglable de la page d'accueil (config/landing.yaml) : clips de démo, formules, packs et lesquels sont « les plus populaires »."""
import logging
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)


class Plan(BaseModel):
    key: Literal["decouverte", "clippeur", "pro"] | None = None
    name: str
    price_eur: float
    clips: int                    # clips par mois
    hours: float                  # heures de vidéo analysées par mois (recherche des moments)
    popular: bool = False


class Pack(BaseModel):
    key: Literal["clips_20", "hours_5"]
    price_eur: float
    clips: int = 0
    hours: float = 0
    popular: bool = False


class Demo(BaseModel):
    key: str            # fichier du stockage, hors comptes (préfixe landing/) : jamais purgé
    title: str
    duration: float


class Landing(BaseModel):
    demos: list[Demo] = []
    plans: list[Plan] = [Plan(key="decouverte", name="Découverte", price_eur=10, clips=30, hours=4),
                         Plan(key="clippeur", name="Clippeur", price_eur=29, clips=70, hours=10, popular=True),
                         Plan(key="pro", name="Pro", price_eur=59, clips=145, hours=20)]
    packs: list[Pack] = [Pack(key="clips_20", price_eur=9.99, clips=20, popular=True),
                         Pack(key="hours_5", price_eur=5.99, hours=5)]


def load_landing(config_dir: Path) -> Landing:
    path = config_dir / "landing.yaml"
    if not path.exists():
        return Landing()
    try:
        return Landing.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValidationError) as e:
        log.warning("landing.yaml invalide, valeurs par défaut : %s", e)
        return Landing()
