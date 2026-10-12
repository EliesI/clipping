"""Outils communs des tests de bout en bout : appels admin à l'API, comptes jetables (dont un rattaché au clip
testé), connexion par le formulaire ou par cookie de session."""
import json
import re
import os
import urllib.error
import urllib.parse
import urllib.request
import uuid
from contextlib import contextmanager
from http.cookies import SimpleCookie

BASE = os.environ.get("E2E_BASE_URL", "http://web:3000")
API = os.environ.get("E2E_API_URL", "http://api:8000")
CLIP = int(os.environ["E2E_CLIP_ID"])
TOKEN = os.environ.get("E2E_ADMIN_TOKEN", "")
if not TOKEN:
    raise RuntimeError("CF_ADMIN_TOKEN manquant dans .env")
PASSWORD = "motdepasse-e2e"
SESSION_COOKIE = "cf_session"

# libellés du formulaire de connexion selon la langue
LOGIN = {
    "fr": {"path": "/fr/connexion", "email": "E-mail", "password": "Mot de passe", "submit": "Se connecter"},
    "en": {"path": "/en/login", "email": "Email", "password": "Password", "submit": "Sign in"},
}


def api(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(f"{API}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Admin-Token": TOKEN})
    with urllib.request.urlopen(req) as r:
        return json.load(r) if r.status != 204 else None


def new_identity() -> tuple[str, str]:
    """E-mail (préfixe `e2e-`, repéré au nettoyage) et pseudo uniques d'un compte jetable."""
    tag = uuid.uuid4().hex[:8]
    return f"e2e-{tag}@exemple.test", f"e2e{tag}"


def _post(path: str, body: dict):
    req = urllib.request.Request(f"{API}{path}", method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req)


def create_account(verified: bool = True, locale: str = "fr") -> tuple[str, str]:
    """Crée un compte jetable par l'API (`POST /auth/signup`, CGU acceptées) ; adresse confirmée par la route
    d'administration sauf `verified=False` ; `locale` : langue des e-mails. Donne (e-mail, pseudo)."""
    email, username = new_identity()
    _post("/auth/signup", {"email": email, "password": PASSWORD, "username": username, "accept_terms": True,
                         "locale": locale}).close()
    if verified:
        api("POST", f"/admin/users/{urllib.parse.quote(email)}/verify")
    return email, username


def mails_to(email: str) -> list[dict]:
    """E-mails mis en file pour cette adresse (le plus récent d'abord) ; hors prod seulement."""
    return api("GET", f"/admin/mails?to={urllib.parse.quote(email)}")


def link_from_mail(email: str, template: str) -> str:
    """Chemin et requête du lien du dernier e-mail `template` (le site local ne connaît pas CF_SITE_URL)."""
    for mail in mails_to(email):
        if mail["template"] == template:
            u = urllib.parse.urlsplit(mail["context"]["link"])
            return f"{u.path}?{u.query}"
    raise AssertionError(f"aucun e-mail {template} pour {email}")


def delete_account(email: str) -> None:
    """Supprime un compte jetable ; absent (jamais créé) : rien à faire."""
    try:
        api("DELETE", f"/admin/users/{urllib.parse.quote(email)}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise


@contextmanager
def disposable_account(locale: str = "fr"):
    """Compte jetable supprimé à la fin, même en cas d'échec ; donne (e-mail, pseudo)."""
    email, username = create_account(locale=locale)
    try:
        yield email, username
    finally:
        delete_account(email)


@contextmanager
def account_owning_clip():
    """Crée un compte jetable, lui rattache la vidéo du clip testé ; à la fin, rend la vidéo à son propriétaire
    d'avant et supprime le compte. Donne l'e-mail du compte."""
    video_id = api("GET", f"/clips/{CLIP}")["video_id"]
    previous = api("GET", f"/videos/{video_id}")["owner_email"]
    email, _ = create_account()
    try:
        api("POST", "/admin/assign-owner", {"email": email, "video_ids": [video_id]})
        yield email
    finally:
        try:
            api("POST", "/admin/assign-owner", {"email": previous, "video_ids": [video_id]})
        finally:
            delete_account(email)


def session_token(email: str, password: str = PASSWORD) -> str:
    """Connexion par l'API : valeur du cookie de session (à poser dans un contexte Playwright)."""
    with _post("/auth/login", {"email": email, "password": password}) as r:
        for header in r.headers.get_all("Set-Cookie") or []:
            jar = SimpleCookie(header)
            if SESSION_COOKIE in jar:
                return jar[SESSION_COOKIE].value
    raise AssertionError("pas de cookie de session à la connexion")


def session_cookie(email: str) -> dict:
    return {"name": SESSION_COOKIE, "value": session_token(email), "url": BASE, "httpOnly": True, "sameSite": "Lax"}


def end_session(token: str) -> None:
    """Ferme la session côté API (`POST /auth/logout`) sans toucher au cookie du navigateur : session expirée."""
    # Origin du site : l'API refuse une requête qui modifie des données venant d'ailleurs (contrôle CSRF)
    req = urllib.request.Request(f"{API}/auth/logout", method="POST",
                                 headers={"Cookie": f"{SESSION_COOKIE}={token}", "Origin": BASE})
    urllib.request.urlopen(req).close()


def fill_login(page, email: str, locale: str = "fr", password: str = PASSWORD) -> None:
    """Remplit et envoie le formulaire de connexion de la page courante (son « suite » reste celui de l'URL)."""
    labels = LOGIN[locale]
    page.get_by_label(labels["email"]).fill(email)
    page.get_by_label(labels["password"], exact=True).fill(password)
    page.get_by_role("button", name=labels["submit"]).click()


def log_in(page, email: str, suite: str = "/fr/app", locale: str = "fr", password: str = PASSWORD) -> None:
    page.goto(f"{BASE}{LOGIN[locale]['path']}?suite={urllib.parse.quote(suite, safe='')}", wait_until="load")
    fill_login(page, email, locale, password)
    page.wait_for_url(f"{BASE}{suite}", timeout=20000)
    dismiss_release_notes(page)


def dismiss_release_notes(page) -> None:
    """Notes de version d'une version sortie le jour même (montrées aux comptes créés ce jour-là) : refermées."""
    button = page.get_by_role("button", name=re.compile("^(J'ai compris|Got it)$"))
    try:
        button.wait_for(state="visible", timeout=3000)
        button.click()
    except Exception:   # noqa: BLE001 — pas de fenêtre : rien à fermer
        pass


def wait_hydrated(page, selector: str = "main") -> None:
    """Attend que React ait pris la main sur l'élément (avant : clics et saisies sans effet sur l'état)."""
    page.wait_for_function(
        "s => { const el = document.querySelector(s); return !!el && Object.keys(el).some(k => k.startsWith('__react')); }",
        arg=selector, timeout=20000)


def give_credits(email: str, clips: int, minutes: int = 240) -> dict:
    """Donne des clips et des minutes d'analyse (réserve des packs) à un compte jetable par l'administration ;
    renvoie la vue d'administration après le dernier ajustement."""
    path = f"/admin/credits/{urllib.parse.quote(email)}"
    out: dict = {}
    for unit, delta in (("clips", clips), ("minutes", minutes)):
        if delta:
            out = api("POST", path, {"delta": delta, "pool": "pack", "unit": unit, "note": "e2e"})
    return out


def delete_video(video_id: int) -> None:
    """Supprime une vidéo ajoutée par un test (le pipeline ne la traite pas jusqu'au bout)."""
    try:
        api("DELETE", f"/admin/videos/{video_id}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
