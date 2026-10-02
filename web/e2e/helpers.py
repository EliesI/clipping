"""Outils communs des tests de bout en bout : appels admin à l'API, compte jetable rattaché au clip testé."""
import json
import os
import urllib.error
import urllib.request
import uuid
from contextlib import contextmanager

BASE = os.environ.get("E2E_BASE_URL", "http://web:3000")
API = os.environ.get("E2E_API_URL", "http://api:8000")
CLIP = int(os.environ["E2E_CLIP_ID"])
TOKEN = os.environ.get("E2E_ADMIN_TOKEN", "")
if not TOKEN:
    raise RuntimeError("CF_ADMIN_TOKEN manquant dans .env")
PASSWORD = "motdepasse-e2e"


def api(method: str, path: str, body: dict | None = None):
    req = urllib.request.Request(f"{API}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Admin-Token": TOKEN})
    with urllib.request.urlopen(req) as r:
        return json.load(r) if r.status != 204 else None


@contextmanager
def account_owning_clip():
    """Crée un compte jetable, lui rattache la vidéo du clip testé ; à la fin, rend la vidéo à son propriétaire
    d'avant et supprime le compte. Donne l'e-mail du compte."""
    email = f"e2e-{uuid.uuid4().hex[:8]}@exemple.test"
    video_id = api("GET", f"/clips/{CLIP}")["video_id"]
    previous = api("GET", f"/videos/{video_id}")["owner_email"]
    signup = urllib.request.Request(f"{API}/auth/signup", method="POST",
                                    data=json.dumps({"email": email, "password": PASSWORD}).encode(),
                                    headers={"Content-Type": "application/json"})
    urllib.request.urlopen(signup).close()
    try:
        api("POST", "/admin/assign-owner", {"email": email, "video_ids": [video_id]})
        yield email
    finally:
        try:
            api("POST", "/admin/assign-owner", {"email": previous, "video_ids": [video_id]})
        finally:
            api("DELETE", f"/admin/users/{email}")


def fill_login(page, email: str) -> None:
    """Remplit et envoie le formulaire de connexion de la page courante (son « suite » reste celui de l'URL)."""
    page.get_by_label("E-mail").fill(email)
    page.get_by_label("Mot de passe").fill(PASSWORD)
    page.get_by_role("button", name="Se connecter").click()


def log_in(page, email: str, suite: str = "/app") -> None:
    page.goto(f"{BASE}/connexion?suite={suite}", wait_until="load")
    fill_login(page, email)
    page.wait_for_url(f"{BASE}{suite}", timeout=20000)
