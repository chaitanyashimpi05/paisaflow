"""Reusable FastAPI dependencies: who is calling, and are they allowed?

Every protected route declares `user: CurrentUser = Depends(get_current_user)`.
The user ID always comes from the session in the database, never from the request body or URL (Rule 8).
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Request
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.cookies import SESSION_COOKIE
from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import hash_token
from app.models import User, UserSession


def _not_logged_in() -> AppError:
    return AppError(401, "UNAUTHENTICATED", "Please log in to continue.")


@dataclass(frozen=True)
class CurrentUser:
    id: int
    name: str
    email: str
    role: str
    session_id: int


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise _not_logged_in()

    settings = get_settings()
    now = datetime.now(UTC)
    row = db.execute(
        select(UserSession, User)
        .join(User, User.id == UserSession.user_id)
        .where(
            UserSession.token_hash == hash_token(token),
            UserSession.revoked_at.is_(None),  # logged out
            UserSession.expires_at > now,  # absolute timeout
            UserSession.last_seen_at > now - timedelta(hours=settings.session_idle_timeout_hours),  # idle timeout
        )
    ).first()
    if row is None:
        raise _not_logged_in()
    session, user = row

    # Sliding idle timeout: record activity, but at most every few minutes.
    if session.last_seen_at < now - timedelta(seconds=settings.session_touch_interval_seconds):
        db.execute(update(UserSession).where(UserSession.id == session.id).values(last_seen_at=now))
        db.commit()

    # The role is read fresh from the users table on every request, so a demoted admin loses access immediately.
    return CurrentUser(id=user.id, name=user.name, email=user.email, role=user.role, session_id=session.id)


def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.role != "admin":
        raise AppError(403, "FORBIDDEN", "You don't have access to this page.")
    return user
