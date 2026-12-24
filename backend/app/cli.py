"""Small admin commands, run from the backend folder.

    python -m app.cli make-admin you@example.com     # give an existing account the admin role
    python -m app.cli remove-admin you@example.com   # take it away again

There is deliberately no API endpoint that creates admins: whoever can run this already has
access to the server and its database.
"""

import argparse
import sys

from sqlalchemy import update

from app.core.db import get_sessionmaker
from app.models import User


def _set_role(email: str, role: str) -> int:
    with get_sessionmaker()() as db:
        changed = db.execute(update(User).where(User.email == email).values(role=role)).rowcount
        db.commit()
    if not changed:
        print(f"No account with email {email!r}. Sign up first, then run this again.", file=sys.stderr)
        return 1
    print(f"{email} is now: {role}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("make-admin", "remove-admin"):
        sub.add_parser(name).add_argument("email")
    args = parser.parse_args(argv)
    return _set_role(args.email.strip().lower(), "admin" if args.command == "make-admin" else "user")


if __name__ == "__main__":
    raise SystemExit(main())
