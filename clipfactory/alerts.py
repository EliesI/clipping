"""Alertes à l'administrateur (CF_ADMIN_EMAIL, spec D4 §7) : plus de 5 tâches en échec définitif en une heure,
webhook Stripe en erreur, sauvegarde échouée. Au plus une alerte par sujet et par heure (trace : les e-mails
`admin_alert` de la file). Le même fil fait le ménage des tables de passage (limites, liens, e-mails envoyés)."""
import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import mailer, ratelimit, youtube_auth
from clipfactory.accounts import purge_tokens
from clipfactory.db.models import EmailOutbox, Task, TaskState
from clipfactory.settings import get_settings

log = logging.getLogger("clipfactory.alerts")
THROTTLE = timedelta(hours=1)
FAILED_TASKS_PER_HOUR = 5


def admin_alert(s: Session, kind: str, text: str) -> bool:
    to = get_settings().admin_email
    if not to:
        log.warning("alerte %s (CF_ADMIN_EMAIL vide, rien n'est envoyé) : %s", kind, text)
        return False
    since = datetime.now(timezone.utc) - THROTTLE
    recent = s.scalar(select(EmailOutbox.id).where(
        EmailOutbox.template == "admin_alert", EmailOutbox.context["kind"].astext == kind,
        EmailOutbox.created_at > since).limit(1))
    if recent is not None:
        return False
    mailer.queue(s, to, "admin_alert", "fr", kind=kind, text=text[:3000],
                 when=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"))
    return True


def check_failed_tasks(s: Session, now: datetime | None = None) -> bool:
    now = now or datetime.now(timezone.utc)
    n = s.scalar(select(func.count()).select_from(Task).where(
        Task.state == TaskState.FAILED, Task.finished_at > now - timedelta(hours=1)))
    if n <= FAILED_TASKS_PER_HOUR:
        return False
    return admin_alert(s, "failed_tasks", f"{n} tâches en échec définitif depuis une heure. Détail : "
                                          f"docker compose exec api clip status (ou GET /tasks?state=failed).")


def housekeeping(s: Session) -> None:
    ratelimit.purge(s)
    purge_tokens(s)
    mailer.purge_sent(s)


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
    next_youtube = 0.0
    while True:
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
        time.sleep(interval_s)
