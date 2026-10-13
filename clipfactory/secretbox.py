"""Chiffrement des jetons des réseaux sociaux en base (Fernet : AES-128-CBC + HMAC-SHA256), clé CF_TOKEN_KEY.

Une fuite de la base seule ne donne pas accès aux comptes TikTok. Clé à générer avec `clip tiktok cle`."""
from cryptography.fernet import Fernet, InvalidToken

from clipfactory.settings import get_settings


class SecretError(Exception):
    """Clé absente ou jeton illisible (clé changée) : le compte doit être reconnecté."""


def new_key() -> str:
    return Fernet.generate_key().decode("ascii")


def _box(key: str | None = None) -> Fernet:
    key = key if key is not None else get_settings().token_key
    if not key:
        raise SecretError("CF_TOKEN_KEY absente")
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise SecretError("CF_TOKEN_KEY invalide") from None


def seal(text: str, key: str | None = None) -> str:
    return _box(key).encrypt(text.encode()).decode("ascii")


def open_(token: str, key: str | None = None) -> str:
    try:
        return _box(key).decrypt(token.encode("ascii")).decode()
    except (InvalidToken, UnicodeError):
        raise SecretError("jeton illisible (clé changée ?)") from None
