"""Soldes : registre en ajout seul (credit_entry) et soldes par compte (credit_balance), tenus dans la même
transaction ; le solde est verrouillé (SELECT … FOR UPDATE) pendant chaque opération.

Deux unités : les **clips** (1 par moment choisi ou vidéo courte) et les **minutes d'analyse** (minutes commencées de
la plage d'une vidéo longue). Chacune a ses pools : `monthly` (quota de la formule, remis à zéro au renouvellement),
`pack` (jamais remis à zéro), `none` (trace d'un compte sans limite, sans effet sur le solde). On consomme d'abord le
mois, puis les packs. Une opération portant une `stripe_ref` déjà vue est ignorée. Aucune fonction ne valide :
l'appelant valide (avec la vidéo créée, l'événement Stripe enregistré…).
"""
import math
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from clipfactory.db.models import AppUser, CreditBalance, CreditEntry, CreditKind, CreditPool, CreditUnit, Video

CLIPS, MINUTES = CreditUnit.CLIPS, CreditUnit.MINUTES
UNITS = (CLIPS, MINUTES)
# colonnes de credit_balance par unité : (mois, packs)
_COLUMNS = {CLIPS: ("monthly", "pack"), MINUTES: ("minutes_monthly", "minutes_pack")}


@dataclass(frozen=True)
class Quota:
    """Quantités d'une formule ou d'un pack."""
    clips: int = 0
    minutes: int = 0

    def get(self, unit: str) -> int:
        return self.minutes if unit == MINUTES else self.clips


class InsufficientCredits(Exception):
    def __init__(self, needed: int, available: int, unit: str = CLIPS):
        super().__init__(f"solde insuffisant ({unit}) : {needed} nécessaires, {available} disponibles")
        self.needed, self.available, self.unit = needed, available, unit


class NegativeBalance(Exception):
    """Un ajustement rendrait un solde négatif."""


def minutes_for(duration_s: float) -> int:
    """Minutes commencées (au moins 1) ; arrondi au millième pour ignorer le bruit des calculs flottants."""
    return max(1, math.ceil(round(duration_s, 3) / 60))


def lock_balance(s: Session, user_id: int) -> CreditBalance:
    """Solde du compte, verrouillé jusqu'à la fin de la transaction (créé à zéro s'il manque)."""
    s.execute(insert(CreditBalance).values(user_id=user_id, monthly=0, pack=0, minutes_monthly=0, minutes_pack=0)
              .on_conflict_do_nothing(index_elements=["user_id"]))
    return s.execute(select(CreditBalance).where(CreditBalance.user_id == user_id).with_for_update()
                     .execution_options(populate_existing=True)).scalar_one()


def _get(bal: CreditBalance, unit: str, pool: str) -> int:
    return getattr(bal, _COLUMNS[unit][0 if pool == CreditPool.MONTHLY else 1]) or 0


def _bump(bal: CreditBalance, unit: str, pool: str, delta: int) -> None:
    col = _COLUMNS[unit][0 if pool == CreditPool.MONTHLY else 1]
    setattr(bal, col, (getattr(bal, col) or 0) + delta)


def balance(s: Session, user_id: int, unit: str = CLIPS) -> tuple[int, int]:
    """(mois, packs) d'une unité."""
    row = s.get(CreditBalance, user_id)
    return (_get(row, unit, CreditPool.MONTHLY), _get(row, unit, CreditPool.PACK)) if row is not None else (0, 0)


def _add(s: Session, user_id: int, delta: int, pool: CreditPool, kind: CreditKind, *, unit: str = CLIPS,
         video_id: int | None = None, stripe_ref: str | None = None, note: str | None = None) -> CreditEntry:
    entry = CreditEntry(user_id=user_id, delta=delta, unit=str(unit), pool=pool.value, kind=kind.value,
                        video_id=video_id, stripe_ref=stripe_ref, note=note)
    s.add(entry)
    s.flush()
    return entry


def refs(stripe_ref: str) -> list[str]:
    """Références qu'un événement Stripe peut écrire (clips : la référence nue, minutes : suffixée)."""
    return [stripe_ref, f"{stripe_ref}:{MINUTES}"]


def _seen(s: Session, stripe_ref: str) -> bool:
    """Événement déjà appliqué (une de ses références existe, quelle que soit l'unité accordée)."""
    return s.scalar(select(CreditEntry.id).where(CreditEntry.stripe_ref.in_(refs(stripe_ref))).limit(1)) is not None


def _ref(stripe_ref: str, unit: str) -> str:
    """Référence d'une ligne : celle de l'événement pour les clips, suffixée pour les minutes (unicité)."""
    return stripe_ref if unit == CLIPS else f"{stripe_ref}:{unit}"


def reserve(s: Session, user: AppUser, video: Video, amount: int, unit: str = CLIPS) -> None:
    bal = lock_balance(s, user.id)
    if user.unlimited:
        _add(s, user.id, -amount, CreditPool.NONE, CreditKind.USAGE_UNLIMITED, unit=unit, video_id=video.id)
        return
    monthly, pack = _get(bal, unit, CreditPool.MONTHLY), _get(bal, unit, CreditPool.PACK)
    if monthly + pack < amount:
        raise InsufficientCredits(amount, monthly + pack, unit)
    from_monthly = min(monthly, amount)
    from_pack = amount - from_monthly
    if from_monthly:
        _bump(bal, unit, CreditPool.MONTHLY, -from_monthly)
        _add(s, user.id, -from_monthly, CreditPool.MONTHLY, CreditKind.RESERVE, unit=unit, video_id=video.id)
    if from_pack:
        _bump(bal, unit, CreditPool.PACK, -from_pack)
        _add(s, user.id, -from_pack, CreditPool.PACK, CreditKind.RESERVE, unit=unit, video_id=video.id)
    from clipfactory.notifications import low_credits
    low_credits(s, user.id)


def refund(s: Session, video: Video, reason: str) -> int:
    """Rend à chaque pool de chaque unité ce que la réservation de la vidéo y a pris, une seule fois. La part du mois
    n'est pas rendue si une remise à zéro de cette unité a eu lieu depuis la réservation (elle aurait expiré) ; une
    ligne à 0 marque alors le remboursement comme fait."""
    if video.owner_id is None:
        return 0
    bal = lock_balance(s, video.owner_id)   # sérialise deux remboursements de la même vidéo
    if s.scalar(select(CreditEntry.id).where(CreditEntry.video_id == video.id,
                                             CreditEntry.kind == CreditKind.REFUND)) is not None:
        return 0
    reserves = s.scalars(select(CreditEntry).where(CreditEntry.video_id == video.id,
                                                   CreditEntry.kind == CreditKind.RESERVE)).all()
    if not reserves:
        return 0
    total = 0
    for unit in UNITS:
        mine = [r for r in reserves if r.unit == unit]
        if not mine:
            continue
        first = min(r.id for r in mine)
        expired = s.scalar(select(CreditEntry.id).where(CreditEntry.user_id == video.owner_id,
                                                        CreditEntry.unit == unit,
                                                        CreditEntry.kind == CreditKind.EXPIRE_MONTHLY,
                                                        CreditEntry.id > first)) is not None
        for pool in (CreditPool.MONTHLY, CreditPool.PACK):
            taken = -sum(r.delta for r in mine if r.pool == pool)
            if taken <= 0 or (pool is CreditPool.MONTHLY and expired):
                continue
            _add(s, video.owner_id, taken, pool, CreditKind.REFUND, unit=unit, video_id=video.id, note=reason)
            _bump(bal, unit, pool, taken)
            total += taken
    if total == 0:
        _add(s, video.owner_id, 0, CreditPool.MONTHLY, CreditKind.REFUND, unit=reserves[0].unit, video_id=video.id,
             note=f"{reason} (quota du mois expiré)")
    return total


def release_unused(s: Session, video: Video, used: int, reason: str) -> int:
    """Vidéo envoyée directement (1 clip réservé par tranche de 2 min 30) : rend les clips réservés mais non obtenus,
    aux packs d'abord puis au mois (ordre inverse de la réservation), une seule fois. Renvoie le nombre rendu."""
    if video.owner_id is None:
        return 0
    bal = lock_balance(s, video.owner_id)
    if s.scalar(select(CreditEntry.id).where(CreditEntry.video_id == video.id,
                                             CreditEntry.kind == CreditKind.REFUND)) is not None:
        return 0
    reserves = s.scalars(select(CreditEntry).where(CreditEntry.video_id == video.id, CreditEntry.unit == CLIPS,
                                                   CreditEntry.kind.in_((CreditKind.RESERVE,
                                                                         CreditKind.USAGE_UNLIMITED)))).all()
    unused = -sum(r.delta for r in reserves) - max(0, used)
    if unused <= 0:
        return 0
    if any(r.kind == CreditKind.USAGE_UNLIMITED for r in reserves):     # compte sans limite : trace corrigée
        _add(s, video.owner_id, unused, CreditPool.NONE, CreditKind.USAGE_UNLIMITED, unit=CLIPS, video_id=video.id,
             note=reason)
        return unused
    left = unused
    for pool in (CreditPool.PACK, CreditPool.MONTHLY):
        give = min(left, -sum(r.delta for r in reserves if r.pool == pool))
        if give > 0:
            _add(s, video.owner_id, give, pool, CreditKind.REFUND, unit=CLIPS, video_id=video.id, note=reason)
            _bump(bal, CLIPS, pool, give)
            left -= give
    return unused - left


def renew(s: Session, user_id: int, quota: Quota, stripe_ref: str) -> bool:
    """Renouvellement (ou création) de l'abonnement : le reliquat du mois expire, le quota de la formule est accordé,
    pour chaque unité."""
    bal = lock_balance(s, user_id)
    if _seen(s, stripe_ref):
        return False
    for unit in UNITS:
        ref = _ref(stripe_ref, unit)
        _add(s, user_id, -_get(bal, unit, CreditPool.MONTHLY), CreditPool.MONTHLY, CreditKind.EXPIRE_MONTHLY,
             unit=unit, stripe_ref=f"{ref}:expire")
        _add(s, user_id, quota.get(unit), CreditPool.MONTHLY, CreditKind.GRANT_MONTHLY, unit=unit, stripe_ref=ref)
        _bump(bal, unit, CreditPool.MONTHLY, quota.get(unit) - _get(bal, unit, CreditPool.MONTHLY))
    return True


def upgrade(s: Session, user_id: int, old: Quota, new: Quota, stripe_ref: str, *,
            remaining_s: int | None = None, period_s: int | None = None) -> bool:
    """Passage à une formule supérieure en cours de période : la différence de quota de chaque unité est accordée
    tout de suite, au prorata du temps restant de la période (comme la facture du portail), arrondie à l'unité
    supérieure. Sans dates de période valides, toute la différence."""
    diffs = {u: new.get(u) - old.get(u) for u in UNITS}
    if all(d <= 0 for d in diffs.values()):
        return False
    bal = lock_balance(s, user_id)
    if _seen(s, stripe_ref):
        return False
    for unit, diff in diffs.items():
        if diff <= 0:
            continue
        if remaining_s is not None and period_s and 0 <= remaining_s < period_s:
            diff = -(-diff * remaining_s // period_s)
        _add(s, user_id, diff, CreditPool.MONTHLY, CreditKind.GRANT_MONTHLY, unit=unit,
             stripe_ref=_ref(stripe_ref, unit), note=f"formule supérieure : {old.get(unit)} → {new.get(unit)}")
        _bump(bal, unit, CreditPool.MONTHLY, diff)
    return True


def grant_pack(s: Session, user_id: int, quota: Quota, stripe_ref: str) -> bool:
    bal = lock_balance(s, user_id)
    if _seen(s, stripe_ref):
        return False
    for unit in UNITS:
        if quota.get(unit) > 0:
            _add(s, user_id, quota.get(unit), CreditPool.PACK, CreditKind.GRANT_PACK, unit=unit,
                 stripe_ref=_ref(stripe_ref, unit))
            _bump(bal, unit, CreditPool.PACK, quota.get(unit))
    return True


def expire(s: Session, user_id: int, stripe_ref: str) -> bool:
    """Fin d'abonnement : plus de renouvellement pour remettre le mois à zéro, son reliquat expire tout de suite
    (les packs restent)."""
    bal = lock_balance(s, user_id)
    if _seen(s, stripe_ref):
        return False
    for unit in UNITS:
        _add(s, user_id, -_get(bal, unit, CreditPool.MONTHLY), CreditPool.MONTHLY, CreditKind.EXPIRE_MONTHLY,
             unit=unit, stripe_ref=_ref(stripe_ref, unit), note="fin de l'abonnement")
        _bump(bal, unit, CreditPool.MONTHLY, -_get(bal, unit, CreditPool.MONTHLY))
    return True


def adjust(s: Session, user_id: int, delta: int, pool: str, note: str, unit: str = CLIPS) -> None:
    """Correction manuelle (ligne `adjust`) ; refusée si le solde du pool deviendrait négatif."""
    if pool not in (CreditPool.MONTHLY, CreditPool.PACK):
        raise ValueError(f"pool invalide : {pool}")
    if unit not in UNITS:
        raise ValueError(f"unité invalide : {unit}")
    bal = lock_balance(s, user_id)
    current = _get(bal, unit, pool)
    if current + delta < 0:
        raise NegativeBalance(f"solde {unit} {pool} de {current} : impossible de retirer {-delta}")
    _add(s, user_id, delta, CreditPool(pool), CreditKind.ADJUST, unit=unit, note=note)
    _bump(bal, unit, pool, delta)


def check(s: Session) -> list[dict]:
    """Comptes dont le solde diffère de la somme du registre (par unité et pool) : (clips mois, clips packs,
    minutes mois, minutes packs)."""
    slot = {(CLIPS, CreditPool.MONTHLY): 0, (CLIPS, CreditPool.PACK): 1,
            (MINUTES, CreditPool.MONTHLY): 2, (MINUTES, CreditPool.PACK): 3}
    sums: dict[int, list[int]] = {}
    rows = s.execute(select(CreditEntry.user_id, CreditEntry.unit, CreditEntry.pool, func.sum(CreditEntry.delta))
                     .where(CreditEntry.pool != CreditPool.NONE)
                     .group_by(CreditEntry.user_id, CreditEntry.unit, CreditEntry.pool))
    for user_id, unit, pool, total in rows:
        sums.setdefault(user_id, [0, 0, 0, 0])[slot[(unit, pool)]] = int(total)
    stored = {b.user_id: (b.monthly, b.pack, b.minutes_monthly, b.minutes_pack) for b in s.scalars(select(CreditBalance))}
    out = []
    for user_id in sorted(set(sums) | set(stored)):
        ledger = tuple(sums.get(user_id, [0, 0, 0, 0]))
        current = stored.get(user_id, (0, 0, 0, 0))
        if ledger != current:
            out.append({"user_id": user_id, "stored": current, "ledger": ledger})
    return out


def history(s: Session, user_id: int, page: int, per_page: int = 20) -> tuple[list[CreditEntry], bool]:
    """Lignes du registre, les plus récentes d'abord ; `page` commence à 1. Renvoie (lignes, il y en a d'autres)."""
    page = max(1, page)
    rows = s.scalars(select(CreditEntry).where(CreditEntry.user_id == user_id)
                     .order_by(CreditEntry.id.desc()).offset((page - 1) * per_page).limit(per_page + 1)).all()
    return list(rows[:per_page]), len(rows) > per_page
