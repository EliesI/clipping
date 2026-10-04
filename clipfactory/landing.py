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
    credits: int
    popular: bool = False
    preanalysis_h: float = 0      # recherche des moments incluse par période (heures de vidéo)


class Pack(BaseModel):
    key: Literal["100", "500", "1500"]
    popular: bool = False


class Demo(BaseModel):
    key: str            # fichier du stockage, hors comptes (préfixe landing/) : jamais purgé
    title: str
    duration: float


class Landing(BaseModel):
    demos: list[Demo] = []
    plans: list[Plan] = [Plan(key="decouverte", name="Découverte", price_eur=9, credits=120, preanalysis_h=1.5),
                         Plan(key="clippeur", name="Clippeur", price_eur=29, credits=600, popular=True, preanalysis_h=5),
                         Plan(key="pro", name="Pro", price_eur=79, credits=2000, preanalysis_h=15)]
    packs: list[Pack] = [Pack(key="100"), Pack(key="500", popular=True), Pack(key="1500")]


def load_landing(config_dir: Path) -> Landing:
    path = config_dir / "landing.yaml"
    if not path.exists():
        return Landing()
    try:
        return Landing.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValidationError) as e:
        log.warning("landing.yaml invalide, valeurs par défaut : %s", e)
        return Landing()
