"""Adresses du site mises dans les e-mails (chemins localisés identiques à web/src/i18n/routing.ts)."""
from urllib.parse import urlencode

from clipfactory.settings import get_settings

PATHS: dict[str, dict[str, str]] = {
    "home": {"fr": "", "en": ""},
    "verify": {"fr": "/confirmer-email", "en": "/confirm-email"},
    "reset": {"fr": "/nouveau-mot-de-passe", "en": "/reset-password"},
    "clips": {"fr": "/app/clips", "en": "/app/clips"},
    "settings": {"fr": "/app/settings", "en": "/app/settings"},
    "billing": {"fr": "/app/abonnement", "en": "/app/subscription"},
    "terms": {"fr": "/cgv", "en": "/terms"},
    "privacy": {"fr": "/confidentialite", "en": "/privacy"},
}


def link(kind: str, locale: str, **query: str) -> str:
    loc = locale if locale in ("fr", "en") else "fr"
    url = f"{get_settings().site_url.rstrip('/')}/{loc}{PATHS[kind][loc]}"
    return f"{url}?{urlencode(query)}" if query else url
