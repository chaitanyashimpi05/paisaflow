"""Signup, login and logout. Routes handle HTTP; this file handles the rules."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.security import (
    burn_verify_time,
    hash_password,
    hash_token,
    new_token,
    password_needs_rehash,
    verify_password,
)
from app.models import User, UserSession, Wallet

logger = logging.getLogger("paisaflow.auth")

def _invalid_credentials() -> AppError:
    # Identical for "no such email" and "wrong password", so the response never reveals which emails exist.
    return AppError(401, "INVALID_CREDENTIALS", "That email and password don't match. Please try again.")


def _create_session(db: Session, user_id: int, user_agent: str | None) -> str:
    """Store a new session and return the raw token for the cookie. Only its hash is saved."""
    token = new_token()
    db.add(
        UserSession(
            user_id=user_id,
            token_hash=hash_token(token),
            expires_at=datetime.now(UTC) + timedelta(hours=get_settings().session_absolute_ttl_hours),
            user_agent=(user_agent or "")[:500] or None,
        )
    )
    return token


def _revoke(db: Session, token: str | None) -> int | None:
    """Mark the session for this cookie value as revoked. Returns its user_id, or None if nothing was revoked."""
    if not token:
        return None
    return db.execute(
        update(UserSession)
        .where(UserSession.token_hash == hash_token(token), UserSession.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
        .returning(UserSession.user_id)
    ).scalar_one_or_none()


def signup(
    db: Session, *, name: str, email: str, password: str, user_agent: str | None, previous_token: str | None = None
) -> tuple[User, str]:
    """Create the user, their empty wallet and a session, all in ONE database transaction.

    Known trade-off (kept on purpose): a duplicate email returns 409 EMAIL_TAKEN, which tells the caller
    the account exists. The "send money by email" flow must reveal whether a recipient exists anyway
    (like UPI showing the payee's name), and hiding it here properly would need real emails, which a
    demo app doesn't send. We limit the damage with the per-IP signup rate limit.
    """
    user = User(name=name, email=email, password_hash=hash_password(password))  # role defaults to 'user'
    db.add(user)
    try:
        db.flush()  # sends the INSERT now, so a duplicate email fails here
    except IntegrityError as exc:
        db.rollback()
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint == "uq_users_email":
            # The unique constraint, not an earlier SELECT, is what makes this safe when two signups race.
            raise AppError(409, "EMAIL_TAKEN", "An account with this email already exists. Try logging in.") from None
        raise

    db.add(Wallet(user_id=user.id))
    _revoke(db, previous_token)  # whoever was logged in on this browser before is logged out properly
    token = _create_session(db, user.id, user_agent)
    db.commit()
    logger.info("signup_succeeded", extra={"fields": {"user_id": user.id}})
    return user, token


def login(
    db: Session, *, email: str, password: str, user_agent: str | None, previous_token: str | None = None
) -> tuple[User, str]:
    user = db.scalar(select(User).where(User.email == email))
    if user is None:
        burn_verify_time(password)  # same work as a wrong password, so timing doesn't reveal the email
        logger.info("login_failed", extra={"fields": {"reason": "unknown_email"}})
        raise _invalid_credentials()
    if not verify_password(user.password_hash, password):
        logger.info("login_failed", extra={"fields": {"reason": "wrong_password", "user_id": user.id}})
        raise _invalid_credentials()

    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)

    # On a shared computer the previous person's session must die, not just get its cookie overwritten.
    _revoke(db, previous_token)
    # Always a brand-new token on login: an attacker can't plant a session ID beforehand (session fixation).
    token = _create_session(db, user.id, user_agent)
    db.commit()
    logger.info("login_succeeded", extra={"fields": {"user_id": user.id}})
    return user, token


def logout(db: Session, token: str | None) -> None:
    """Revoke the session row in the DB, so the cookie is useless even if someone copied it."""
    user_id = _revoke(db, token)
    db.commit()
    if user_id is not None:
        logger.info("logout", extra={"fields": {"user_id": user_id}})
