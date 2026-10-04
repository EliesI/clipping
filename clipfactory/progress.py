"""Avancement réel d'une étape longue (E3 phase 2) : `report(étape, pourcentage)` depuis le rendu, le recadrage, la
transcription ou la pré-analyse. Le destinataire dépend de la machine (`use`) : RunPod (`progress_update`, relu par
le répartiteur), PC (envoyé avec le signal de vie), worker local (écrit en base). Au plus un envoi toutes les 5 s ;
un avancement perdu ne fait jamais échouer la tâche."""
import logging
import time
from collections.abc import Callable
from datetime import datetime, timezone

log = logging.getLogger(__name__)
MIN_INTERVAL_S = 5.0

_sink: Callable[[dict], None] | None = None
_last_sent = float("-inf")
_last: dict | None = None


def use(sink: Callable[[dict], None] | None) -> None:
    """Installe (ou retire, None) le destinataire de l'avancement de la tâche en cours."""
    global _sink, _last_sent, _last
    _sink, _last_sent, _last = sink, float("-inf"), None


def last() -> dict | None:
    """Dernier avancement mesuré (même retenu par la limite d'envoi)."""
    return _last


def report(step: str, pct: float) -> None:
    global _last_sent, _last
    if _sink is None:
        return
    _last = {"step": step, "pct": max(0, min(100, int(round(pct)))), "at": datetime.now(timezone.utc).isoformat()}
    now = time.monotonic()
    if _last["pct"] < 100 and now - _last_sent < MIN_INTERVAL_S:
        return
    _last_sent = now
    try:
        _sink(_last)
    except Exception as e:  # noqa: BLE001 — l'avancement ne doit jamais casser l'étape
        log.debug("avancement non transmis : %s", e)
