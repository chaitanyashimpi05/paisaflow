"""Small admin commands, run from the backend folder.

    python -m app.cli make-admin you@example.com     # give an existing account the admin role
    python -m app.cli remove-admin you@example.com   # take it away again
    python -m app.cli seed-demo [--password ...]     # demo accounts + a month of history (empty database only)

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


def _rupees(paise: int) -> str:
    """'INR 12,345.50' with Indian grouping. Plain ASCII, so it prints on any Windows console."""
    whole, fraction = divmod(paise, 100)
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups = [head[max(0, i - 2) : i] for i in range(len(head), 0, -2)][::-1]
    return f"INR {','.join([*groups, tail]) if head else tail}.{fraction:02d}"


def _seed_demo(password: str | None) -> int:
    from app.demo_seed import SeedError, seed_demo

    try:
        with get_sessionmaker()() as db:
            result = seed_demo(db, password=password)
    except SeedError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"Demo data ready: {result.transactions} transactions, {result.open_alerts} open fraud alerts.\n")
    print("Log in at http://localhost:5173 with any of these accounts:")
    for a in result.accounts:
        extra = "admin, reviews fraud alerts" if a.role == "admin" else _rupees(a.balance_paise)
        print(f"  {a.email:<20} {a.name:<12} {extra}")
    print(f"\nPassword for all of them: {result.password}")
    if password is None:
        print("(Random, and shown only now. Run with --password to choose one.)")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("make-admin", "remove-admin"):
        sub.add_parser(name).add_argument("email")
    seed = sub.add_parser("seed-demo", help="add demo accounts and a month of history to an empty database")
    seed.add_argument("--password", help="password for every demo account (default: a random one, printed at the end)")
    args = parser.parse_args(argv)
    if argv is None:  # real command line: send the audit line to the same JSON logs as the app
        from app.core.config import get_settings
        from app.core.logging import configure_logging

        configure_logging(get_settings().log_level)
    if args.command == "seed-demo":
        return _seed_demo(args.password)
    return _set_role(args.email.strip().lower(), "admin" if args.command == "make-admin" else "user")


if __name__ == "__main__":
    raise SystemExit(main())
