"""Rapprochement de la facture RunPod (spec D2 §5) : facture du point d'accès par jour (API de facturation RunPod,
en dollars) relue toutes les heures par le répartiteur, comparée à la somme des coûts des tâches RunPod
(usage_cost.worker = runpod). L'écart vient du temps de chauffe, des démarrages et des tentatives réessayées."""
import logging
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from clipfactory.costs import load_costs
from clipfactory.db.models import RunpodBillingDay, UsageCost
from clipfactory.queue import utcnow
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.runpod_billing")


def sync(sf: sessionmaker[Session], client, now: datetime | None = None, days: int = 3) -> int:
    """Relit la facture des `days` derniers jours (UTC) et l'enregistre ; renvoie le nombre de jours lus."""
    now = now or utcnow()
    start = datetime.combine((now - timedelta(days=days)).date(), time.min, tzinfo=timezone.utc)
    per_day: dict[date, list] = defaultdict(lambda: [0.0, 0])
    for rec in client.billing(start, now):
        if rec.get("serverlessId") not in (None, "", client.endpoint_id):
            continue
        day = datetime.fromisoformat(str(rec["startTime"]).replace("Z", "+00:00")).astimezone(timezone.utc).date()
        per_day[day][0] += float(rec.get("totalAmount") or 0)
        per_day[day][1] += int(rec.get("timeBilledMs") or 0)   # absent de l'API v2 : 0 (colonne gardée)
    usd_eur = load_costs(get_settings().config_dir).usd_eur
    with sf() as s:
        for day, (usd, ms) in per_day.items():
            values = {"amount_usd": usd, "amount_eur": usd * usd_eur, "billed_ms": ms, "fetched_at": now}
            s.execute(insert(RunpodBillingDay).values(day=day, **values)
                      .on_conflict_do_update(index_elements=["day"], set_=values))
        s.commit()
    return len(per_day)


def _pct(gap: float | None, billed: float | None) -> float | None:
    return round(gap / billed * 100, 1) if gap is not None and billed else None


def report(s: Session, since: date | None = None, today: date | None = None) -> dict:
    today = today or utcnow().date()
    since = since or today.replace(day=1)
    billed = {r.day: r for r in s.scalars(select(RunpodBillingDay).where(RunpodBillingDay.day >= since))}
    day_col = func.date(func.timezone("UTC", UsageCost.created_at))
    tasks = {d: (float(eur or 0), int(ms or 0)) for d, eur, ms in s.execute(
        select(day_col, func.sum(UsageCost.gpu_eur), func.sum(UsageCost.billed_ms))
        .where(UsageCost.worker == "runpod", day_col >= since).group_by(day_col))}
    days, total_billed, total_tasks = [], 0.0, 0.0
    for d in sorted(set(billed) | set(tasks)):
        b = billed.get(d)
        t_eur, t_ms = tasks.get(d, (0.0, 0))
        b_eur = b.amount_eur if b is not None else None
        gap = b_eur - t_eur if b_eur is not None else None
        if b_eur is not None:                      # écart total : seulement les jours dont la facture est lue
            total_billed += b_eur
            total_tasks += t_eur
        days.append({"day": d.isoformat(), "billed_eur": round(b_eur, 4) if b_eur is not None else None,
                     "billed_s": round(b.billed_ms / 1000) if b is not None else None,
                     "tasks_eur": round(t_eur, 4), "tasks_s": round(t_ms / 1000),
                     "gap_eur": round(gap, 4) if gap is not None else None, "gap_pct": _pct(gap, b_eur)})
    gap_total = total_billed - total_tasks
    return {"since": since.isoformat(), "days": days,
            "total": {"billed_eur": round(total_billed, 4), "tasks_eur": round(total_tasks, 4),
                      "gap_eur": round(gap_total, 4), "gap_pct": _pct(gap_total, total_billed)}}
