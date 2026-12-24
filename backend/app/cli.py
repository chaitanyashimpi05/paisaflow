"""Small admin commands, run from the backend folder.

    python -m app.cli make-admin you@example.com     # give an existing account the admin role
    python -m app.cli remove-admin you@example.com   # take it away again

There is deliberately no API endpoint that creates admins: whoever can run this already has
access to the server and its database.
"""

import argparse
import getpass
import logging
import sys

from sqlalchemy import func, select, update

from app.core.db import get_sessionmaker
from app.models import User

logger = logging.getLogger("paisaflow.admin")


def _set_role(email: str, role: str) -> int:
    with get_sessionmaker()() as db:
        changed = db.execute(update(User).where(User.email == email).values(role=role)).rowcount
        admins_left = db.scalar(select(func.count()).select_from(User).where(User.role == "admin"))
        db.commit()
    if not changed:
        print(f"No account with email {email!r}. Sign up first, then run this again.", file=sys.stderr)
        return 1
    # Audit line: privilege changes must be traceable (who ran it on the server, and for whom).
    logger.info("role_changed", extra={"fields": {"email": email, "role": role, "os_user": getpass.getuser()}})
    print(f"{email} is now: {role}")
    if admins_left == 0:
        print("Warning: there are no admins left. Nobody can review fraud alerts until you add one.", file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("make-admin", "remove-admin"):
        sub.add_parser(name).add_argument("email")
    args = parser.parse_args(argv)
    if argv is None:  # real command line: send the audit line to the same JSON logs as the app
        from app.core.config import get_settings
        from app.core.logging import configure_logging

        configure_logging(get_settings().log_level)
    return _set_role(args.email.strip().lower(), "admin" if args.command == "make-admin" else "user")


if __name__ == "__main__":
    raise SystemExit(main())
