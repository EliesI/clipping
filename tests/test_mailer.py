import re

import httpx
import pytest

from clipfactory import mailer, site_links
from clipfactory.db.models import EmailOutbox
from clipfactory.settings import get_settings

CTX = {
    "welcome": {"username": "moi", "link": "https://clipy.fr/fr/app/clips?ajouter=1"},
    "verify_email": {"username": "moi", "link": "https://clipy.fr/fr/confirmer-email?jeton=abc"},
    "reset_password": {"username": "moi", "link": "https://clipy.fr/fr/nouveau-mot-de-passe?jeton=abc"},
    "clips_ready": {"username": "moi", "title": "Ma vidéo", "count": 4, "link": "https://clipy.fr/fr/app/clips",
                    "settings_link": "https://clipy.fr/fr/app/settings?onglet=notifications"},
    "moments_ready": {"username": "moi", "title": "Ma rediff", "count": 12,
                      "link": "https://clipy.fr/fr/app/videos/1/moments",
                      "settings_link": "https://clipy.fr/fr/app/settings?onglet=notifications"},
    "low_credits": {"username": "moi", "remaining": "3 clips et 25 min", "quota": "70 clips et 10 h", "pack": "0 clip et 0 min", "renew_date": "12/11/2026",
                    "link": "https://clipy.fr/fr/app/abonnement"},
    "admin_alert": {"kind": "backup", "text": "pg_dump a échoué", "when": "2026-10-03 03:00 UTC"},
    "tiktok_failed": {"username": "moi", "title": "Le moment", "reason": "refusé par TikTok (spam_risk)",
                      "link": "https://clipy.fr/fr/app/clips?clip=3"},
}
LEFTOVER = re.compile(r"\$\{?[a-z_]+")


@pytest.mark.parametrize("template", mailer.TEMPLATES)
@pytest.mark.parametrize("locale", ["fr", "en"])
def test_every_template_renders_in_both_languages(template, locale):
    mail = mailer.render(template, locale, CTX[template])
    assert mail.subject.strip() and "\n" not in mail.subject
    for part in (mail.subject, mail.text, mail.html):
        assert not LEFTOVER.search(part), part
    if "link" in CTX[template]:
        assert CTX[template]["link"] in mail.text and CTX[template]["link"] in mail.html
    expected = "fr" if template == "admin_alert" else locale       # alertes : français seulement
    assert f'<html lang="{expected}">' in mail.html
    assert mailer.TEAM[expected] in mail.text and "@" in mail.text.split("-- ")[-1]


def test_languages_differ():
    fr = mailer.render("verify_email", "fr", CTX["verify_email"])
    en = mailer.render("verify_email", "en", CTX["verify_email"])
    assert fr.subject != en.subject and "Confirme" in fr.subject and "Confirm" in en.subject


def test_html_escapes_values_but_text_keeps_them():
    mail = mailer.render("clips_ready", "fr", {**CTX["clips_ready"], "title": "<script>x</script>"})
    assert "&lt;script&gt;" in mail.html and "<script>" not in mail.html
    assert "<script>x</script>" in mail.text


def test_unknown_template_or_missing_variable_fails():
    with pytest.raises(ValueError):
        mailer.render("inconnu", "fr", {})
    with pytest.raises(KeyError):
        mailer.render("verify_email", "fr", {"username": "moi"})


def test_queue_then_journal_outside_prod(session, caplog):
    caplog.set_level("INFO", logger="clipfactory.mail")
    mailer.queue(session, "moi@ex.fr", "verify_email", "en", **CTX["verify_email"])
    session.commit()
    assert mailer.deliver_pending(session) == 1
    row = session.query(EmailOutbox).one()
    assert row.sent_at is not None and row.attempts == 1 and row.context["link"].endswith("jeton=abc")
    assert "Confirm" in caplog.text and CTX["verify_email"]["link"] in caplog.text
    assert mailer.deliver_pending(session) == 0                    # déjà envoyé


def test_queue_checks_variables_at_once(session):
    with pytest.raises(KeyError):
        mailer.queue(session, "moi@ex.fr", "verify_email", "fr", username="moi")


def test_resend_payload_idempotency_and_secret_context_wiped(session, monkeypatch):
    monkeypatch.setenv("CF_RESEND_API_KEY", "re_test")
    monkeypatch.setenv("CF_BREVO_API_KEY", "xkeysib-test")              # Resend prime dès que sa clé est réglée
    get_settings.cache_clear()
    calls = []

    def fake_post(url, **kw):
        calls.append((url, kw))
        return httpx.Response(200, json={"id": "abc"})
    monkeypatch.setattr(mailer, "_real_send", lambda: True)
    monkeypatch.setattr(mailer, "_post", fake_post)
    row = mailer.queue(session, "moi@ex.fr", "reset_password", "fr", **CTX["reset_password"])
    session.commit()
    assert mailer.deliver_pending(session) == 1
    url, kw = calls[0]
    assert url == mailer.RESEND_URL and kw["headers"]["Authorization"] == "Bearer re_test"
    assert kw["headers"]["Idempotency-Key"] == f"clipy-outbox-{row.id}"
    body = kw["json"]
    assert body["from"] == "Clipy <no-reply@clipy.fr>" and body["to"] == ["moi@ex.fr"] and body["subject"]
    assert CTX["reset_password"]["link"] in body["html"] and CTX["reset_password"]["link"] in body["text"]
    assert session.query(EmailOutbox).one().context == {}
    get_settings.cache_clear()


def test_brevo_payload_and_secret_context_wiped(session, monkeypatch):
    monkeypatch.setenv("CF_RESEND_API_KEY", "")
    monkeypatch.setenv("CF_BREVO_API_KEY", "xkeysib-test")
    get_settings.cache_clear()
    calls = []

    def fake_post(url, **kw):
        calls.append((url, kw))
        return httpx.Response(201, json={"messageId": "<1@brevo>"})
    monkeypatch.setattr(mailer, "_real_send", lambda: True)
    monkeypatch.setattr(mailer, "_post", fake_post)
    mailer.queue(session, "moi@ex.fr", "reset_password", "fr", **CTX["reset_password"])
    session.commit()
    assert mailer.deliver_pending(session) == 1
    url, kw = calls[0]
    assert url == mailer.BREVO_URL and kw["headers"]["api-key"] == "xkeysib-test"
    body = kw["json"]
    assert body["sender"] == {"name": "Clipy", "email": "no-reply@clipy.fr"}
    assert body["to"] == [{"email": "moi@ex.fr"}] and body["subject"]
    assert CTX["reset_password"]["link"] in body["htmlContent"] and CTX["reset_password"]["link"] in body["textContent"]
    assert session.query(EmailOutbox).one().context == {}         # lien de réinitialisation effacé une fois parti
    get_settings.cache_clear()


def test_failures_back_off_then_give_up_and_alert(session, monkeypatch):
    from datetime import datetime, timedelta, timezone
    monkeypatch.setattr(mailer, "_real_send", lambda: True)
    monkeypatch.setattr(mailer, "_post", lambda url, **kw: httpx.Response(500, text="panne"))
    monkeypatch.setenv("CF_ADMIN_EMAIL", "admin@ex.fr")
    get_settings.cache_clear()
    mailer.queue(session, "moi@ex.fr", "verify_email", "fr", **CTX["verify_email"])
    session.commit()
    row = session.query(EmailOutbox).filter_by(template="verify_email").one()
    assert mailer.deliver_pending(session) == 0
    assert mailer.deliver_pending(session) == 0                       # pas de nouvel essai avant l'échéance
    session.refresh(row)
    assert row.attempts == 1
    wait = row.next_attempt_at - datetime.now(timezone.utc)
    assert timedelta(seconds=50) < wait <= timedelta(minutes=1)
    for n, delay in enumerate(mailer.RETRY_DELAYS[1:], start=2):
        row.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
        mailer.deliver_pending(session)
        session.refresh(row)
        assert row.attempts == n
        assert abs((row.next_attempt_at - datetime.now(timezone.utc)) - delay) < timedelta(seconds=30)
    assert [d.total_seconds() for d in mailer.RETRY_DELAYS] == [60, 300, 1800, 7200, 43200]
    assert session.query(EmailOutbox).filter_by(template="admin_alert").count() == 0
    row.next_attempt_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    session.commit()
    mailer.deliver_pending(session)
    session.refresh(row)
    assert row.attempts == mailer.MAX_ATTEMPTS and row.sent_at is None and "500" in row.error
    alert = session.query(EmailOutbox).filter_by(template="admin_alert").one()
    assert alert.to_email == "admin@ex.fr" and alert.context["kind"] == "mail_abandoned"
    get_settings.cache_clear()


def test_site_links(monkeypatch):
    monkeypatch.setenv("CF_SITE_URL", "https://clipy.fr/")
    get_settings.cache_clear()
    assert site_links.link("verify", "en", jeton="a b") == "https://clipy.fr/en/confirm-email?jeton=a+b"
    assert site_links.link("reset", "fr", jeton="x") == "https://clipy.fr/fr/nouveau-mot-de-passe?jeton=x"
    assert site_links.link("settings", "de", onglet="notifications") == "https://clipy.fr/fr/app/settings?onglet=notifications"
    assert site_links.link("billing", "en") == "https://clipy.fr/en/app/subscription"
    assert site_links.link("billing", "de") == "https://clipy.fr/fr/app/abonnement"
    assert site_links.link("home", "en") == "https://clipy.fr/en"
    get_settings.cache_clear()


def test_admin_mails_route(sf, data_dir, monkeypatch):
    from fastapi.testclient import TestClient

    from clipfactory.api.app import app, get_session
    admin_token = "test-admin"
    monkeypatch.setenv("CF_ADMIN_TOKEN", admin_token)
    get_settings.cache_clear()

    def override():
        with sf() as s:
            yield s
    app.dependency_overrides[get_session] = override
    try:
        client = TestClient(app)
        with sf() as s:
            mailer.queue(s, "moi@ex.fr", "verify_email", "fr", **CTX["verify_email"])
            s.commit()
        assert client.get("/admin/mails", params={"to": "Moi@Ex.fr"}).status_code == 403   # jeton exigé
        rows = client.get("/admin/mails", params={"to": "Moi@Ex.fr"}, headers={"X-Admin-Token": admin_token}).json()
        assert [r["template"] for r in rows] == ["verify_email"] and rows[0]["context"]["link"].endswith("abc")
        monkeypatch.setattr(mailer, "_real_send", lambda: True)            # prod : les liens ne sortent jamais
        r = client.get("/admin/mails", params={"to": "moi@ex.fr"}, headers={"X-Admin-Token": admin_token})
        assert r.status_code == 404
    finally:
        app.dependency_overrides.clear()
        get_settings.cache_clear()


def test_design_logo_button_fallback_and_unsubscribe():
    m = mailer.render("clips_ready", "fr", CTX["clips_ready"])
    assert 'src="http' in m.html and "/email/logo.png" in m.html and 'bgcolor="#7C3AED"' in m.html
    assert "Copie ce lien" in m.html and "Se désabonner" in m.html and "Se désabonner" in m.text
    v = mailer.render("verify_email", "en", CTX["verify_email"])
    assert "Unsubscribe" not in v.html and "Button not working?" in v.html
    a = mailer.render("admin_alert", "fr", CTX["admin_alert"])
    assert "#7C3AED\" style=\"background" not in a.html and "Copie ce lien" not in a.html


def test_clip_plural():
    one = mailer.render("clips_ready", "en", {**CTX["clips_ready"], "count": 1})
    many = mailer.render("clips_ready", "fr", {**CTX["clips_ready"], "count": 6})
    assert "1 clip " in one.text and "1 clips" not in one.text and "6 clips" in many.text


def test_clip_plural():
    one = mailer.render("clips_ready", "en", {**CTX["clips_ready"], "count": 1})
    many = mailer.render("clips_ready", "fr", {**CTX["clips_ready"], "count": 6})
    assert "1 clip " in one.text and "1 clips" not in one.text and "6 clips" in many.text
