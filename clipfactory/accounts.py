"""Comptes du site : mots de passe (argon2id), sessions (jeton aléatoire dont seul le SHA-256 est en base),
limite des essais de connexion."""
import hashlib
import re
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from clipfactory.db.models import AppUser, LoginAttempt, UserSession

COOKIE = "cf_session"
SESSION_DAYS = 30
MAX_FAILURES = 10
FAILURE_WINDOW = timedelta(minutes=15)
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_hasher = PasswordHasher()


def normalize_email(email: str) -> str:
    return email.strip().lower()


def valid_email(email: str) -> bool:
    return bool(EMAIL.match(email))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def open_session(s: Session, user: AppUser) -> str:
    token = secrets.token_urlsafe(32)
    s.add(UserSession(user_id=user.id, token_hash=_digest(token),
                      expires_at=datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)))
    return token


def close_other_sessions(s: Session, user: AppUser, keep_token: str | None) -> None:
    """Ferme toutes les sessions du compte sauf celle du jeton donné (changement de mot de passe)."""
    q = delete(UserSession).where(UserSession.user_id == user.id)
    if keep_token:
        q = q.where(UserSession.token_hash != _digest(keep_token))
    s.execute(q)


def user_for_token(s: Session, token: str | None) -> AppUser | None:
    if not token:
        return None
    row = s.scalar(select(UserSession).where(UserSession.token_hash == _digest(token)))
    if row is None:
        return None
    if row.expires_at <= datetime.now(timezone.utc):
        s.delete(row)
        s.commit()
        return None
    return row.user


def close_session(s: Session, token: str | None) -> None:
    if token:
        s.execute(delete(UserSession).where(UserSession.token_hash == _digest(token)))


def too_many_attempts(s: Session, email: str) -> bool:
    since = datetime.now(timezone.utc) - FAILURE_WINDOW
    n = s.scalar(select(func.count()).select_from(LoginAttempt)
                 .where(LoginAttempt.email == email, LoginAttempt.at > since))
    return n >= MAX_FAILURES


def record_failure(s: Session, email: str) -> None:
    s.add(LoginAttempt(email=email))


def clear_failures(s: Session, email: str) -> None:
    s.execute(delete(LoginAttempt).where(LoginAttempt.email == email))
