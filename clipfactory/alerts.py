"""Alertes à l'administrateur (CF_ADMIN_EMAIL, spec D4 §7) : plus de 5 tâches en échec définitif en une heure,
webhook Stripe en erreur, sauvegarde échouée. Au plus une alerte par sujet et par heure (trace : les e-mails
`admin_alert` de la file). Le même fil fait le ménage des tables de passage (limites, liens, e-mails envoyés)."""
import logging
import time

import httpx
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, not_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import mailer, ratelimit, youtube_auth
from clipfactory.accounts import purge_tokens
from clipfactory.db.models import EmailOutbox, Task, TaskState
from clipfactory.queue import AGENT_TASK
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.alerts")
THROTTLE = timedelta(hours=1)
FAILED_TASKS_PER_HOUR = 5


def telegram(text: str) -> bool:
    """Message Telegram à l'administrateur (CF_TELEGRAM_BOT_TOKEN, CF_TELEGRAM_CHAT_ID) ; False si non configuré
    ou en échec (l'e-mail reste envoyé)."""
    st = get_settings()
    if not (st.telegram_bot_token and st.telegram_chat_id):
        return False
    try:
        r = httpx.post(f"https://api.telegram.org/bot{st.telegram_bot_token}/sendMessage", timeout=10,
                       json={"chat_id": st.telegram_chat_id, "text": text[:4000], "disable_web_page_preview": True})
        r.raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.warning("alerte Telegram non envoyée : %s", type(e).__name__)   # l'adresse contient le jeton
        return False


def admin_alert(s: Session, kind: str, text: str) -> bool:
    to = get_settings().admin_email
    if not to:
        log.warning("alerte %s (CF_ADMIN_EMAIL vide, rien n'est envoyé) : %s", kind, text)
        telegram(f"⚠️ Clipy — {kind}\n\n{text}")
        return False
    since = datetime.now(timezone.utc) - THROTTLE
    recent = s.scalar(select(EmailOutbox.id).where(
        EmailOutbox.template == "admin_alert", EmailOutbox.context["kind"].astext == kind,
        EmailOutbox.created_at > since).limit(1))
    if recent is not None:
        return False
    telegram(f"⚠️ Clipy — {kind}\n\n{text}")
    mailer.queue(s, to, "admin_alert", "fr", kind=kind, text=text[:3000],
                 when=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    return True


def check_failed_tasks(s: Session, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    # sans les tâches de l'agent : celles closes à l'échéance de la passe sont dans son récapitulatif
    n = s.scalar(select(func.count()).select_from(Task).where(
        Task.state == TaskState.FAILED, Task.finished_at > now - timedelta(hours=1),
        not_(func.coalesce(AGENT_TASK, False))))
    if n <= FAILED_TASKS_PER_HOUR:
        return False
    return admin_alert(s, "failed_tasks", f"{n} tâches en échec définitif depuis une heure. Détail : "
                                          f"docker compose exec api clip status (ou GET /tasks?state=failed).")


def housekeeping(s: Session) -> None:
    ratelimit.purge(s)
    purge_tokens(s)
    mailer.purge_sent(s)
    from clipfactory import feedback
    feedback.purge(s)                     # journal de pilotage : 24 mois
    from clipfactory import traffic
    traffic.purge(s)                      # mesure d'audience : 13 mois


def check_youtube(s: Session) -> bool:
    """Essai réel de YouTube avec les cookies et le proxy ; alerte s'il échoue deux fois de suite."""
    if not youtube_auth.enabled():
        return False
    error = youtube_auth.check()
    if error is not None:
        time.sleep(30)
        error = youtube_auth.check()
    if error is None:
        log.info("YouTube répond (cookies et proxy)")
        return False
    return youtube_auth.alert(s, error)


def watch(sf: sessionmaker[Session], interval_s: float = 300) -> None:
    from clipfactory.shutdown import STOP
    next_youtube = 0.0
    while not STOP.is_set():
        try:
            with sf() as s:
                check_failed_tasks(s)
                housekeeping(s)
                if time.monotonic() >= next_youtube:
                    next_youtube = time.monotonic() + get_settings().youtube_check_interval_s
                    check_youtube(s)
                s.commit()
        except Exception:
            log.exception("surveillance")
        STOP.wait(interval_s)
