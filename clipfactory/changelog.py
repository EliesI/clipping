"""Notes de version (config/changelog.yaml) : page « Notes de version » et fenêtre du tableau de bord tant que la
dernière version n'a pas été vue par le compte (AppUser.seen_release). Un compte créé après la dernière version ne
la voit pas en fenêtre : elle ne lui apprend rien."""
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

import yaml
from pydantic import BaseModel

from clipfactory.settings import get_settings


class Notes(BaseModel):
    title: str
    items: list[str]


class Release(BaseModel):
    version: str
    date: date
    fr: Notes
    en: Notes


class Changelog(BaseModel):
    releases: list[Release]


@lru_cache
def _load(path: str) -> Changelog:
    return Changelog.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def load(config_dir: Path | None = None) -> Changelog:
    return _load(str((config_dir or get_settings().config_dir) / "changelog.yaml"))


def latest(config_dir: Path | None = None) -> Release | None:
    releases = load(config_dir).releases
    return releases[0] if releases else None


def unseen(seen: str | None, created_at: datetime, config_dir: Path | None = None) -> bool:
    """La dernière version est à montrer : pas encore vue, et sortie après la création du compte."""
    last = latest(config_dir)
    return last is not None and seen != last.version and last.date >= created_at.date()


def view(release: Release, locale: str) -> dict:
    notes = release.en if locale == "en" else release.fr
    return {"version": release.version, "date": release.date.isoformat(), "title": notes.title, "items": notes.items}
