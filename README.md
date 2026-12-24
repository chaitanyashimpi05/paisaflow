# PaisaFlow

A full-stack digital wallet that uses **demo money only**. There are no real payments, bank details or KYC.

> The full README (architecture diagram, screenshots, deployment) comes in phase 7.

## Run it with Docker (recommended)

```powershell
Copy-Item .env.example .env      # then edit POSTGRES_PASSWORD (letters and digits only)
docker compose up --build        # API at http://localhost:8000/api/docs
docker compose run --rm backend pytest   # run the test suite against real Postgres
```

## Run it without Docker (Windows, PowerShell)

Needs Python 3.13 and PostgreSQL 16 running on `localhost:5432`, with a `paisaflow` role that owns the `paisaflow` and `paisaflow_test` databases.

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\alembic.exe upgrade head                     # create tables in the dev DB
.\.venv\Scripts\python.exe -m pytest                         # tests use paisaflow_test
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload  # http://localhost:8000/api/docs
.\.venv\Scripts\python.exe -m app.cli make-admin you@example.com  # after signing up: open the admin pages
```

No API endpoint can create an admin, on purpose. Only someone with access to the server can.

## Fraud flags

Transfers are **flagged, never blocked**. An admin reviews them at `/api/admin/fraud-alerts`. The thresholds are in `app/core/config.py`:

| Rule | Fires when |
|---|---|
| `velocity` | the sender's 5th transfer within 60 seconds (and every one after it) |
| `large_amount` | one transfer of ₹50,000 or more |
| `large_new_receiver` | ₹10,000 or more to someone the sender has never paid before |

The rules run inside the transfer's own DB transaction, so a transfer and its alerts are saved together or not at all. The sender isn't told about a flag, because that would show a fraudster where the thresholds are. `/api/admin/stats` rebuilds every wallet's balance from the ledger and reports `books_balanced`.

## Security notes and known trade-offs

- **Sessions** live in the database. The browser holds a `__Host-` httpOnly cookie, and the DB stores only a SHA-256 of it. Logout, or logging in as someone else on the same browser, revokes the old session server-side.
- **CSRF** is stopped by SameSite=Lax cookies, an Origin allowlist, and a double-submit token on every POST/PATCH/DELETE (login included).
- **Login rate limits:** 5 attempts a minute per (IP, account), and 100 *failed* logins a minute per IP. Only failures count per IP, so many real users sharing one IP (mobile NAT, an office) aren't blocked. After 10 failed logins in 15 minutes an account is "under attack": each IP then gets 3 tries for it (the owner survives a typo), with a hard cap of 100 attempts for the account across all IPs. These two counters are incremented atomically before the password check, so parallel requests can't slip past.
- **Trade-off, accepted:** an attacker who uses up the whole under-attack cap can block that account until the 15-minute window ends. Real products add a CAPTCHA or an email unlock link at that point; this demo doesn't send emails.
- **Trade-off, accepted on purpose:** signup answers `409 EMAIL_TAKEN` for an existing email, which reveals that the account exists. "Send money by email" has to show whether a recipient exists anyway (like UPI showing the payee name), and hiding it properly would need real emails. This is limited by the per-IP signup rate limit.
- **Transfer rate limit:** 10 attempts a minute per user, failures included. A transfer answers "no such account" differently from "not enough money", so without a limit it could be used to check which emails have accounts.
- **Behind a proxy**, set `TRUSTED_PROXY_COUNT` so rate limits see real client IPs. Otherwise `X-Forwarded-For` is ignored, because clients can fake it.

## Project layout

- `backend/` contains FastAPI, SQLAlchemy 2, Alembic and the pytest tests
- `frontend/` contains React + Vite (added in phase 5)
