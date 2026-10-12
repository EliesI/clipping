"""Facturation du compte connecté (formule, soldes, historique, Checkout, portail) et webhook Stripe."""
import logging
from typing import Literal

import stripe
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, model_validator
from sqlalchemy import select

from clipfactory import alerts, billing, credits
from clipfactory.api.deps import SessionDep, current_user, verified_user
from clipfactory.db.models import AppUser, Video
from clipfactory.landing import load_landing
from clipfactory.notifications import monthly_quota
from clipfactory.settings import get_settings

log = logging.getLogger(__name__)
router = APIRouter(prefix="/billing")


class CheckoutIn(BaseModel):
    plan: Literal["decouverte", "clippeur", "pro"] | None = None
    pack: Literal["clips_20", "hours_5"] | None = None

    @model_validator(mode="after")
    def _one(self) -> "CheckoutIn":
        if (self.plan is None) == (self.pack is None):
            raise ValueError("donner soit `plan`, soit `pack`")
        return self


def _unavailable(e: Exception) -> HTTPException:
    log.warning("paiement indisponible : %s", e)
    return HTTPException(503, {"code": "billing_unavailable"})


def _catalog() -> dict | None:
    try:
        cat = billing.catalog()
    except (billing.BillingUnavailable, billing.BillingError) as e:
        log.warning("catalogue Stripe indisponible : %s", e)
        return None

    cfg = load_landing(get_settings().config_dir)
    popular = {f"plan_{p.key}" for p in cfg.plans if p.popular and p.key} | {f"pack_{p.key}" for p in cfg.packs if p.popular}

    def item(p: billing.Price) -> dict:
        return {"key": p.key, "clips": p.clips, "minutes": p.minutes, "amount_cents": p.amount_cents,
                "popular": p.lookup_key in popular}
    return {"plans": [item(cat[f"plan_{k}"]) for k in billing.PLANS],
            "packs": [item(cat[f"pack_{k}"]) for k in billing.PACKS]}


def balances(s, user: AppUser) -> dict:
    """Soldes du compte par unité ; `quota` : octrois du mois depuis la dernière remise à zéro (dénominateur des
    barres), seulement pour un abonnement en cours."""
    row = billing.subscription_of(s, user.id)
    active = row is not None and row.status in ("active", "past_due")
    out: dict = {"unlimited": user.unlimited}
    for unit in credits.UNITS:
        monthly, pack = credits.balance(s, user.id, unit)
        quota = monthly_quota(s, user.id, unit) if active else 0
        out[str(unit)] = {"monthly": monthly, "pack": pack, "total": monthly + pack, "quota": max(quota, monthly)}
    return out


@router.get("")
def get_billing(request: Request, s: SessionDep, page: int = Query(1, ge=1, le=10_000)) -> dict:
    user = current_user(request, s)
    row = billing.subscription_of(s, user.id)
    rows, more = credits.history(s, user.id, page)
    ids = {r.video_id for r in rows if r.video_id is not None}
    titles = dict(s.execute(select(Video.id, Video.title).where(Video.id.in_(ids))).all()) if ids else {}
    return {
        "plan": row.plan if row else None,
        "status": row.status if row else None,
        "current_period_end": row.current_period_end.isoformat() if row and row.current_period_end else None,
        "pending_plan": row.pending_plan if row else None,
        "cancel_at_period_end": bool(row and row.cancel_at_period_end),
        "unlimited": user.unlimited,
        "balance": balances(s, user),
        "entries": [{"id": r.id, "delta": r.delta, "unit": r.unit, "pool": r.pool, "kind": r.kind, "video_id": r.video_id,
                     "video_title": titles.get(r.video_id), "note": r.note, "created_at": r.created_at.isoformat()}
                    for r in rows],
        "page": page,
        "has_more": more,
        "catalog": _catalog(),
    }


@router.get("/balance")
def get_balance(request: Request, s: SessionDep) -> dict:
    return balances(s, current_user(request, s))


@router.post("/checkout")
def checkout(body: CheckoutIn, request: Request, s: SessionDep) -> dict:
    user = verified_user(request, s)
    try:
        url = billing.checkout_url(s, user, plan=body.plan, pack=body.pack)
    except billing.AlreadySubscribed:
        raise HTTPException(409, {"code": "already_subscribed"})
    except billing.SubscriptionRequired:
        raise HTTPException(403, {"code": "subscription_required"})
    except (billing.BillingUnavailable, billing.BillingError) as e:
        s.rollback()
        raise _unavailable(e)
    s.commit()   # client Stripe créé à la première fois
    return {"url": url}


@router.post("/portal")
def portal(request: Request, s: SessionDep) -> dict:
    user = current_user(request, s)
    try:
        return {"url": billing.portal_url(s, user)}
    except billing.NoCustomer:
        raise HTTPException(409, {"code": "no_customer"})
    except (billing.BillingUnavailable, billing.BillingError) as e:
        raise _unavailable(e)


@router.get("/checkout-status")
def checkout_status(request: Request, s: SessionDep, session_id: str = Query(min_length=1, max_length=255)) -> dict:
    user = current_user(request, s)
    try:
        done = billing.checkout_done(s, user, session_id)
    except (billing.BillingUnavailable, billing.BillingError) as e:
        raise _unavailable(e)
    if done is None:
        raise HTTPException(404, {"code": "unknown_session"})
    return {"done": done}


@router.post("/webhook")
async def webhook(request: Request, s: SessionDep) -> dict:
    payload = await request.body()
    try:
        event = billing.construct(payload, request.headers.get("stripe-signature", ""))
    except billing.BillingUnavailable as e:
        raise _unavailable(e)
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(400, "signature invalide")

    def process() -> bool:
        try:
            new = billing.handle_event(s, event)
            s.commit()
            return new
        except Exception as e:
            s.rollback()   # 500 : Stripe renverra l'événement
            try:
                alerts.admin_alert(s, "stripe_webhook", f"{event.get('type')} {event.get('id')} : {e!r}")
                s.commit()
            except Exception:
                log.exception("alerte du webhook Stripe")
            raise

    new = await run_in_threadpool(process)
    return {"received": True, "duplicate": not new}
