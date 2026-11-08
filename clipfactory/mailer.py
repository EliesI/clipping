"""E-mails transactionnels (spec D4 §4). Modèles FR/EN dans config/emails (`<nom>.<langue>.txt` : première ligne
`Subject:`, `Preheader:`, `Button:` (libellé ; lien = variable `link`), ligne vide, puis le texte, source du texte brut et
du HTML (gabarit commun layout.html) ; variables `$nom`).

Un e-mail est d'abord écrit dans la file `email_outbox`, dans la transaction qui le décide (inscription, vidéo
terminée…) ; le worker io l'envoie (`deliver_loop`). En prod : API de Resend (Brevo si seule sa clé est réglée). Ailleurs (local,
tests) : le texte est écrit dans les journaux, aucun envoi. Après un envoi réel, les variables (liens de connexion ou
de réinitialisation) sont effacées de la file."""
import html
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from string import Template

import httpx
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session, sessionmaker

from clipfactory import site_links
from clipfactory.db.models import EmailOutbox
from clipfactory.legal import load_legal
from clipfactory.settings import get_settings
from clipfactory.shutdown import STOP

log = logging.getLogger("clipfactory.mail")
RESEND_URL = "https://api.resend.com/emails"
BREVO_URL = "https://api.brevo.com/v3/smtp/email"
TEMPLATES = ("welcome", "verify_email", "reset_password", "clips_ready", "moments_ready", "low_credits", "admin_alert",
             "tiktok_failed")
LOCALES = ("fr", "en")
RETRY_DELAYS = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2),
                timedelta(hours=12))                 # attente après le 1er, 2e… échec ; le suivant est le dernier
MAX_ATTEMPTS = len(RETRY_DELAYS) + 1
UNSUBSCRIBE = {"clips_ready", "moments_ready", "low_credits"}        # e-mails de notification : lien de désabonnement dans le pied
TEAM = {"fr": "L'équipe Clipy", "en": "The Clipy team"}
HELP = {"fr": "Le bouton ne marche pas ? Copie ce lien :", "en": "Button not working? Copy this link:"}
UNSUB = {"fr": "Se désabonner de ces notifications", "en": "Unsubscribe from these notifications"}
FONT = "-apple-system,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


class MailError(Exception):
    pass


@dataclass(frozen=True)
class Mail:
    subject: str
    text: str
    html: str


def _dir():
    return get_settings().config_dir / "emails"


def _paragraphs(body: str, esc) -> str:
    return "\n".join(f'<p style="margin:0 0 16px;">{esc(p).replace(chr(10), "<br>")}</p>'
                     for p in body.split("\n\n") if p.strip())


def _button(label: str, url: str) -> str:
    """Bouton « bulletproof » (table + fond sur la cellule : tient dans Outlook) et lien de secours."""
    return (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:12px 0 20px;"><tr>'
            f'<td align="center" bgcolor="#7C3AED" style="background-color:#7C3AED;border-radius:8px;">'
            f'<a href="{url}" style="display:inline-block;padding:14px 28px;font-family:{FONT};font-size:16px;'
            f'font-weight:600;line-height:1;color:#FFFFFF;text-decoration:none;border-radius:8px;">{label}</a>'
            f'</td></tr></table>')


def render(template: str, locale: str, ctx: dict) -> Mail:
    """Sujet, texte et HTML ; KeyError si une variable manque (vérifié dès la mise en file)."""
    if template not in TEMPLATES:
        raise ValueError(f"modèle d'e-mail inconnu : {template}")
    base = _dir()
    loc = locale if locale in LOCALES else "fr"
    if not (base / f"{template}.{loc}.txt").exists():
        loc = "fr"                                   # alertes de l'administrateur : français seulement
    values = {k: str(v) for k, v in ctx.items()}
    if "count" in values:
        n = int(values["count"])
        values["clips"] = f"{n} clip{'s' if n > 1 else ''}"
    head, _, body = (base / f"{template}.{loc}.txt").read_text(encoding="utf-8").partition("\n\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines())
    if "Subject" not in meta:
        raise ValueError(f"{template}.{loc}.txt : la première ligne doit être « Subject: … »")
    sub = lambda t, v: Template(t).substitute(v)    # noqa: E731
    subject = values.get("subject_prefix", "") + sub(meta["Subject"].strip(), values)   # préfixe : aperçus
    body = body.strip()
    site = get_settings().site_url.rstrip("/")
    settings_link = site_links.link("settings", loc, onglet="notifications")
    contact = load_legal(get_settings().config_dir).editeur.email_contact
    unsub = template in UNSUBSCRIBE
    label, url = meta.get("Button"), values.get("link")
    # texte brut
    text = sub(body, values)
    if label:
        text += f"\n\n{label} :\n{url}"
    text += f"\n\n-- \n{TEAM[loc]}\n{contact}\n"
    if unsub:
        text += f"{UNSUB[loc]} : {settings_link}\n"
    # HTML
    safe = {k: html.escape(v) for k, v in values.items()}
    content = _paragraphs(sub(body, safe), lambda p: p)
    button = ""
    if label:
        button = _button(html.escape(label), safe["link"]) + (
            f'<p class="muted" style="margin:0 0 12px;font-size:13px;line-height:1.5;color:#8E8E93;">{HELP[loc]}<br>'
            f'<a href="{safe["link"]}" style="color:#8E8E93;word-break:break-all;">{safe["link"]}</a></p>')
    footer = f'{html.escape(TEAM[loc])}<br><a href="mailto:{contact}" style="color:#8E8E93;">{html.escape(contact)}</a>'
    if unsub:
        footer += f'<br><a href="{html.escape(settings_link)}" style="color:#8E8E93;">{html.escape(UNSUB[loc])}</a>'
    page = Template((base / "layout.html").read_text(encoding="utf-8")).substitute(
        lang=loc, subject=html.escape(subject), preheader=html.escape(sub(meta.get("Preheader", ""), values)),
        site_url=html.escape(site), content=content, button=button, footer=footer)
    return Mail(subject, text, page)


def queue(s: Session, to: str, template: str, locale: str, **ctx) -> EmailOutbox:
    render(template, locale, ctx)                    # modèle et variables vérifiés dans la transaction appelante
    row = EmailOutbox(to_email=to, template=template, locale=locale if locale in LOCALES else "fr",
                      context={k: str(v) for k, v in ctx.items()})
    s.add(row)
    s.flush()
    return row


def _real_send() -> bool:
    return get_settings().env == "prod"


def _post(url: str, **kw) -> httpx.Response:
    return httpx.post(url, **kw)


def send(to: str, mail: Mail, key: str | None = None) -> str:
    """Envoie tout de suite (Resend en prod, ou Brevo si seule sa clé est réglée ; journaux ailleurs) ; MailError si
    le service refuse. `key` : clé d'idempotence (Resend), un nouvel essai après un délai dépassé ne double pas l'envoi."""
    if not _real_send():
        log.info("e-mail non envoyé (hors prod) à %s — %s\n%s", to, mail.subject, mail.text)
        return "log"
    st = get_settings()
    if st.resend_api_key:
        name, url = "resend", RESEND_URL
        headers = {"Authorization": f"Bearer {st.resend_api_key}", **({"Idempotency-Key": key} if key else {})}
        body = {"from": f"{st.mail_from_name} <{st.mail_from}>", "to": [to], "subject": mail.subject,
                "html": mail.html, "text": mail.text}
    else:
        name, url = "brevo", BREVO_URL
        headers = {"api-key": st.brevo_api_key, "accept": "application/json"}
        body = {"sender": {"name": st.mail_from_name, "email": st.mail_from}, "to": [{"email": to}],
                "subject": mail.subject, "htmlContent": mail.html, "textContent": mail.text}
    try:
        r = _post(url, timeout=15, headers=headers, json=body)
    except httpx.HTTPError as e:
        raise MailError(f"{name} injoignable : {e}") from e
    if r.status_code >= 300:
        raise MailError(f"{name} {r.status_code} : {r.text[:300]}")
    return name


def deliver_pending(s: Session, limit: int = 20) -> int:
    """Envoie les e-mails dus (au plus MAX_ATTEMPTS essais chacun, espacés par RETRY_DELAYS ; l'abandon alerte
    l'administrateur) ; renvoie le nombre envoyés."""
    from clipfactory import alerts                    # import tardif : alerts importe mailer
    now = datetime.now(timezone.utc)
    rows = s.scalars(select(EmailOutbox)
                     .where(EmailOutbox.sent_at.is_(None), EmailOutbox.attempts < MAX_ATTEMPTS,
                            or_(EmailOutbox.next_attempt_at.is_(None), EmailOutbox.next_attempt_at <= now))
                     .order_by(EmailOutbox.id).limit(limit).with_for_update(skip_locked=True)).all()
    sent = 0
    for row in rows:
        row.attempts += 1
        try:
            how = send(row.to_email, render(row.template, row.locale, row.context), key=f"clipy-outbox-{row.id}")
        except Exception as e:
            row.error = str(e)[:2000]
            log.warning("e-mail %s à %s : échec %s/%s : %s", row.id, row.to_email, row.attempts, MAX_ATTEMPTS, e)
            if row.attempts < MAX_ATTEMPTS:
                row.next_attempt_at = now + RETRY_DELAYS[row.attempts - 1]
            else:
                row.next_attempt_at = None
                log.error("e-mail %s à %s abandonné après %s essais", row.id, row.to_email, row.attempts)
                if row.template != "admin_alert":
                    alerts.admin_alert(s, "mail_abandoned", f"E-mail « {row.template} » (n° {row.id}) abandonné après "
                                       f"{row.attempts} essais. Dernière erreur : {row.error}")
            continue
        row.sent_at, row.error = datetime.now(timezone.utc), None
        if how != "log":
            row.context = {}
        sent += 1
    s.commit()
    return sent


def purge_sent(s: Session, days: int = 30) -> int:
    """Efface les e-mails envoyés (ou abandonnés) depuis plus de `days` jours."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return s.execute(delete(EmailOutbox).where(EmailOutbox.created_at < cutoff, or_(
        EmailOutbox.sent_at.is_not(None), EmailOutbox.attempts >= MAX_ATTEMPTS))).rowcount


def deliver_loop(sf: sessionmaker[Session], interval_s: float = 10) -> None:
    while not STOP.is_set():
        try:
            with sf() as s:
                deliver_pending(s)
        except Exception:
            log.exception("envoi des e-mails")
        STOP.wait(interval_s)
