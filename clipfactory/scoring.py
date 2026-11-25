"""Notation des moments : un « potentiel » de 0 à 100, calculé selon le type de vidéo.

Le cerveau ne donne plus une note globale (instable d'un appel à l'autre) mais six critères de 0 à 10 ; les signaux
(chat, clips de spectateurs, « clippez », son) en forment un septième. Chaque type de vidéo pondère ces critères à sa
façon (config/scoring.yaml) : l'émotion et les signaux pour le gaming, la valeur du propos pour un podcast. Sans chat
ni clips de spectateurs, le poids des signaux est réparti sur les autres critères au lieu de compter pour zéro.

Le potentiel est rangé dans `Moment.score` divisé par 10 (échelle 0–10 des seuils existants) et sa grille dans
`Moment.criteria` (badges affichés : les critères les plus forts)."""
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator

from clipfactory.settings import get_settings

KINDS = ("gaming", "discussion", "podcast", "vlog")
DEFAULT_KIND = "discussion"            # type le plus polyvalent : vidéo antérieure ou type inconnu
CRITERIA = ("hook", "standalone", "payoff", "emotion", "value", "rhythm")
SIGNALS = "signals"
BADGE_MIN = 7.0                        # un critère devient un badge à partir de cette note
MAX_BADGES = 3


class Criteria(BaseModel):
    """Grille notée par le cerveau : accroche, autonomie, chute, émotion, valeur du propos, rythme (0–10)."""
    hook: float = Field(0, description="les 3 premières secondes donnent envie de rester")
    standalone: float = Field(0, description="se comprend sans le reste de la vidéo")
    payoff: float = Field(0, description="finit sur une chute, une réponse ou une réaction nette")
    emotion: float = Field(0, description="rire, surprise, clash, tension")
    value: float = Field(0, description="chiffre choc, avis tranché, révélation, conseil utile")
    rhythm: float = Field(0, description="dense, sans temps mort ni digression")

    @field_validator(*CRITERIA, mode="before")
    @classmethod
    def _clamp(cls, v: Any) -> float:
        try:
            return min(10.0, max(0.0, float(v)))
        except (TypeError, ValueError):
            return 0.0


class KindCfg(BaseModel):
    weights: dict[str, float]
    duration: tuple[float, float]
    brief: str = ""
    calibration: dict[str, float] | None = None    # étalement propre au type (sinon celui de tous les types)
    max_duration_s: float | None = None             # durée maximale d'un clip de ce type (sinon celle du profil)


class ScoringCfg(BaseModel):
    kinds: dict[str, KindCfg]
    signal_floor: float = 75
    series_floor: float = 85
    kill_floor: float = 65
    signal_only_max: float = 60
    calibration: dict[str, float] = {"a": 1.0, "b": 0.0}


@lru_cache
def _load(path: str) -> ScoringCfg:
    return ScoringCfg.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


def config(config_dir: Path | None = None) -> ScoringCfg:
    return _load(str((config_dir or get_settings().config_dir) / "scoring.yaml"))


def kind_of(value: str | None) -> str:
    return value if value in KINDS else DEFAULT_KIND


def brief(kind: str | None, config_dir: Path | None = None) -> str:
    """Consignes du type de vidéo, ajoutées aux prompts de recherche et de sélection."""
    return config(config_dir).kinds[kind_of(kind)].brief.strip()


def max_duration(kind: str | None, config_dir: Path | None = None) -> float | None:
    """Durée maximale d'un clip de ce type de vidéo, prioritaire sur celle du profil (None : celle du profil)."""
    return config(config_dir).kinds[kind_of(kind)].max_duration_s if kind else None


def _duration_penalty(duration_s: float, ideal: tuple[float, float]) -> float:
    lo, hi = ideal
    excess = lo - duration_s if duration_s < lo else duration_s - hi if duration_s > hi else 0.0
    return 0.0 if excess <= 0 else 5.0 if excess <= 10 else 10.0 if excess <= 25 else 15.0


def potential(kind: str | None, criteria: Criteria, *, duration_s: float, signals: float | None = None,
              chat: bool = False, floor: bool | float = False,
              config_dir: Path | None = None) -> tuple[float, list[str]]:
    """Potentiel (0–100) et badges. `signals` : force des signaux (0–1) près du moment ; `chat` : la vidéo a un chat
    ou des clips de spectateurs (sinon le poids des signaux est réparti) ; `floor` : moment demandé (« clippez ») ou
    clippé par des spectateurs, jamais sous le plancher (True : `signal_floor`, ou le plancher donné, voir `floor_of`)."""
    cfg = config(config_dir)
    k = cfg.kinds[kind_of(kind)]
    values = {c: getattr(criteria, c) for c in CRITERIA}
    weights = {c: k.weights.get(c, 0.0) for c in CRITERIA}
    if chat and k.weights.get(SIGNALS, 0.0) > 0:
        values[SIGNALS] = 10.0 * min(1.0, max(0.0, signals or 0.0))
        weights[SIGNALS] = k.weights[SIGNALS]
    total = sum(weights.values()) or 1.0
    raw = sum(weights[c] * values[c] for c in weights) * 10 / total
    raw -= _duration_penalty(duration_s, k.duration)
    shown = calibrate(raw, cfg, k)
    if floor:
        shown = max(shown, cfg.signal_floor if floor is True else float(floor))
    strong = sorted((c for c in weights if weights[c] > 0 and values[c] >= BADGE_MIN),
                    key=lambda c: (-values[c] * weights[c], c))
    return round(shown, 1), strong[:MAX_BADGES]


def calibrate(raw: float, cfg: ScoringCfg | None = None, kind: KindCfg | None = None) -> float:
    """Potentiel affiché (0–100) d'un potentiel brut, étalé sur l'échelle réglée par références (celle du type de
    vidéo si elle existe)."""
    cal = (kind.calibration if kind and kind.calibration else None) or (cfg or config()).calibration
    return min(100.0, max(0.0, cal.get("a", 1.0) * raw + cal.get("b", 0.0)))


def floor_of(series: bool, requested: bool, kill: bool = False, config_dir: Path | None = None) -> float | None:
    """Plancher d'un moment : série de kills du joueur (doublé et plus), sinon clip demandé ou de spectateurs, sinon
    kill du joueur (proposé, pas pré-coché)."""
    cfg = config(config_dir)
    return cfg.series_floor if series else cfg.signal_floor if requested else cfg.kill_floor if kill else None


def signal_only(strength: float, floor: bool | float = False, config_dir: Path | None = None) -> float:
    """Potentiel (affiché, non étalé) d'un moment trouvé par les seuls signaux (le cerveau ne l'a pas retenu)."""
    cfg = config(config_dir)
    raw = cfg.signal_only_max * min(1.0, max(0.0, strength))
    return round(max(raw, cfg.signal_floor if floor is True else float(floor)) if floor else raw, 1)


def grid(kind: str | None, criteria: Criteria, badges: list[str]) -> dict:
    """Contenu de `Moment.criteria`."""
    return {"kind": kind_of(kind), "criteria": criteria.model_dump(), "badges": badges}


# ---- type de vidéo deviné à l'ajout ----

# catégories YouTube (identifiants de l'API ou noms de yt-dlp)
_YT_GAMING = {"20", "gaming"}
_YT_VLOG = {"19", "26", "17", "2", "15", "travel & events", "howto & style", "sports", "autos & vehicles",
            "pets & animals"}
_PODCAST_WORDS = re.compile(r"podcast|interview|entretien|talk|débat|debat|émission|emission|épisode|episode|\bep\.?\s?\d|"
                            r"#\d+|\bft\.?\b|\bfeat\.?\b|\bavec\b", re.IGNORECASE)
_TALK_WORDS = re.compile(r"just ?chatting|discussion|irl|talk|podcast|q ?& ?a|faq|réaction|reaction|react",
                         re.IGNORECASE)
PODCAST_MIN_S = 20 * 60                # au-delà de 20 min, une vidéo YouTube parlée est le plus souvent un podcast


def guess_kind(*, twitch: bool, title: str | None = None, category: str | None = None,
               duration_s: float | None = None) -> str:
    """Type de vidéo deviné d'après la source, la catégorie, le titre et la durée (l'utilisateur peut le changer)."""
    title = title or ""
    cat = (category or "").strip().lower()
    if twitch:
        return "discussion" if _TALK_WORDS.search(title) or cat in ("just chatting", "irl", "talk shows & podcasts") \
            else "gaming"
    if cat in _YT_GAMING:
        return "gaming"
    if cat in _YT_VLOG:
        return "vlog"
    if _PODCAST_WORDS.search(title) or (duration_s or 0) >= PODCAST_MIN_S:
        return "podcast"
    return "vlog" if duration_s is not None else DEFAULT_KIND
