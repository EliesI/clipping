"""Identité de l'éditeur et prestataires (config/legal.yaml) : pages légales du site (route GET /legal) et version
des CGU/CGV acceptée à l'inscription. Pas de valeur par défaut : un fichier absent ou incomplet est une erreur."""
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, ValidationError


class Editeur(BaseModel):
    denomination: str = Field(min_length=1)
    forme: str = Field(min_length=1)
    siren: str = Field(pattern=r"^\d{3} ?\d{3} ?\d{3}$")
    siret: str = Field(pattern=r"^\d{3} ?\d{3} ?\d{3} ?\d{5}$")
    adresse: str = Field(min_length=1)
    email_contact: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    telephone: str = Field(pattern=r"^0\d( ?\d{2}){4}$")   # format français : 07 86 88 19 09
    directeur_publication: str = Field(min_length=1)
    tva: str = Field(min_length=1)


class Hebergeur(BaseModel):
    id: Literal["hostinger", "cloudflare", "runpod"]
    nom: str = Field(min_length=1)
    adresse: str | None = None
    site: str = Field(pattern=r"^https://")


class Mediateur(BaseModel):
    nom: str | None = None
    site: str | None = None


class LegalInfo(BaseModel):
    version: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    editeur: Editeur
    hebergeurs: list[Hebergeur]
    mediateur: Mediateur = Mediateur()


def load_legal(config_dir: Path) -> LegalInfo:
    path = config_dir / "legal.yaml"
    try:
        return LegalInfo.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (OSError, yaml.YAMLError, ValidationError) as e:
        raise ValueError(f"config/legal.yaml absent ou invalide : {e}") from e
