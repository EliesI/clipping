"""Réglages de la détection (config/moments.yaml) ; valeurs par défaut si le fichier manque ou est invalide."""
import logging
from pathlib import Path

import yaml
from pydantic import BaseModel, ValidationError

from clipfactory.moments.peaks import AUDIO, CHAT, COMMUNITY, GAME, VOICE

log = logging.getLogger(__name__)


class ChatCfg(BaseModel):
    window_s: int = 10           # débit mesuré sur 10 s glissantes
    baseline_s: int = 300        # rythme normal : médiane sur 5 min
    ratio: float = 3.0           # pic si débit ≥ 3 × rythme normal
    min_rate: float = 2.0        # plancher du rythme normal : un chat de ~5 messages/min doit encore pouvoir piquer
    delay_s: float = 8.0         # le chat réagit après le moment
    emotes: list[str] = ["KEKW", "OMEGALUL", "LUL", "LULW", "ICANT", "Pog", "PogChamp", "POGGERS", "monkaS",
                         "WTF", "MDR", "PTDR", "XD", "😂", "🤣"]
    emote_boost: float = 0.3     # bonus d'intensité si beaucoup d'émotes de rire/choc
    clip_min: int = 3            # pic « le chat demande un clip » : ≥ 3 messages « clip » en 10 s


class AudioCfg(BaseModel):
    baseline_s: int = 300
    min_lu: float = 8.0          # pic si ≥ 8 LU au-dessus du niveau habituel
    min_len_s: int = 1
    floor_lufs: float = -50.0    # en dessous : silence, ignoré dans le niveau habituel


class VoiceCfg(BaseModel):
    lookback_s: float = 60.0     # « clippez » : le moment visé est dans la minute qui précède


class FuseCfg(BaseModel):
    gap_s: float = 30
    pad_s: float = 15
    max_span_s: float = 60       # un candidat ne couvre jamais plus (sinon un stream agité devient un seul bloc)
    weights: dict[str, float] = {COMMUNITY: 1.0, CHAT: 0.8, AUDIO: 0.5, VOICE: 1.0, GAME: 1.0}


class ProposeCfg(BaseModel):
    opus_weight: float = 0.6     # note finale = 10 × (w × note Opus/10 + (1 − w) × score des signaux)
    # sans chat ni clips de spectateurs (vidéo YouTube, podcast) : les seuls signaux sont le son et la voix, qui ratent
    # les moments posés (avis, analyse) ; la note d'Opus pèse alors davantage
    opus_weight_no_chat: float = 0.85
    min_signal: float = 0.5      # candidat sans moment d'Opus gardé s'il atteint ce score
    min_score: float = 5.0       # note finale minimale pour être proposé (potentiel 50/100)
    max_per_hour: int = 12       # plafond interne : au-delà, seuls les meilleurs restent
    precheck_min: float = 8.5    # pré-coché à partir de ce potentiel (85/100, ≈ le 1er cinquième), sans quota : le solde limite
    # tranche de transcription lue par Opus à chaque appel : sur 40 min, il ne garde qu'une dizaine de moments
    chunk_s: int = 1200
    min_duration_s: int = 10
    max_duration_s: int = 90


class MomentsConfig(BaseModel):
    chat: ChatCfg = ChatCfg()
    audio: AudioCfg = AudioCfg()
    voice: VoiceCfg = VoiceCfg()
    fuse: FuseCfg = FuseCfg()
    propose: ProposeCfg = ProposeCfg()


def load_config(config_dir: Path) -> MomentsConfig:
    path = config_dir / "moments.yaml"
    if not path.exists():
        return MomentsConfig()
    try:
        return MomentsConfig.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")) or {})
    except (yaml.YAMLError, ValidationError) as e:
        log.warning("moments.yaml invalide, valeurs par défaut : %s", e)
        return MomentsConfig()
