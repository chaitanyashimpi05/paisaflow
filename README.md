# PaisaFlow

[![CI](https://github.com/chaitanyashimpi05/paisaflow/actions/workflows/ci.yml/badge.svg)](https://github.com/chaitanyashimpi05/paisaflow/actions/workflows/ci.yml)

A full-stack digital wallet: add money, send it to other people by email, and see every movement in a
passbook with a running balance. It uses **demo money only**. There are no real payments, bank details or KYC.

The point of the project is the part you can't see: money that can't be created, lost or spent twice, even
when requests race, retry or fail halfway.

![Dashboard: balance, money in and out over 30 days, recent passbook lines](docs/screenshots/dashboard-light.png)

## What it does

- **Accounts:** sign up, log in, log out. Server-side sessions in httpOnly cookies, with CSRF protection.
- **Add money:** demo top-ups with a ₹50,000 daily limit (India time).
- **Send money:** details → review → paid, with the recipient's masked name shown before you confirm.
- **History:** search, filters (type, direction, dates), "load older" pagination and CSV export. Every line
  shows the balance right after it, like a bank passbook.
- **Admin:** system totals with a live "do the books balance?" check, and fraud alerts to review.
- **UI:** light and dark mode; Indian number formatting (₹1,25,000.00) with aligned digits; works from 320px
  wide; keyboard and screen-reader friendly; respects reduced motion.

## The money rules, and where each one is enforced

| # | Rule | Enforced by |
|---|---|---|
| 1 | Money is an integer number of **paise**, never a float | `BIGINT` columns; strict Pydantic types reject `1.5`, `5.0` and `"5"`; the frontend parses typed text, not floats |
| 2 | Every top-up or transfer is **one DB transaction** | the service layer: all writes commit together or roll back together |
| 3 | **Ledger entries sum to zero** | a deferred constraint trigger checks at COMMIT: exactly two entries, −amount and +amount |
| 4 | User wallets **can't go negative** (only the system wallet that issues demo money can) | `CHECK (is_system OR balance_paise >= 0)` |
| 5 | Wallets are **locked in a consistent order** | `SELECT … FOR UPDATE` in ascending id order, so two opposite transfers can't deadlock |
| 6 | The **idempotency key** is unique per sender | `UNIQUE (initiated_by_user_id, idempotency_key)`. A retry with the same details returns the original; different details get `409` |
| 7 | **No self-transfers**, no zero or negative amounts | `CHECK` constraints plus API validation |
| 8 | Users only see **their own data** | every query is scoped to the session's wallet on the server; someone else's transaction returns `404` |

The ledger is append-only (a trigger blocks `UPDATE`/`DELETE`). The admin stats rebuild every wallet's
balance from the ledger and report whether the books balance.

## Architecture

```mermaid
flowchart LR
    B["Browser<br/>React 19 + TypeScript<br/>TanStack Query, Recharts"]
    subgraph Server
        N["nginx<br/>static app + /api proxy"]
        A["FastAPI<br/>routers → services → SQLAlchemy 2"]
    end
    P[("PostgreSQL 16<br/>constraints, triggers,<br/>row locks, rate-limit counters")]
    B -- "same origin, httpOnly session cookie + CSRF token" --> N
    N -- "/api/*" --> A
    A -- "one DB transaction per money movement" --> P
```

How a transfer runs:

```mermaid
sequenceDiagram
    participant U as Browser
    participant API as FastAPI
    participant DB as PostgreSQL
    U->>API: POST /api/transfers (Idempotency-Key, CSRF token)
    API->>DB: rate-limit counter (own transaction, commits first)
    API->>DB: BEGIN, find receiver
    API->>DB: lock both wallets, lower id first (FOR UPDATE)
    API->>DB: INSERT transaction ON CONFLICT (sender, key) DO NOTHING
    alt key already used
        API-->>U: same details: original result; different details: 409
    else new payment
        API->>DB: check balance, debit, credit, two ledger entries
        API->>DB: fraud rules (flag only, never block)
        API->>DB: COMMIT (deferred trigger checks the ledger)
        API-->>U: 201 with the new balance
    end
```

**Design choices, briefly:**
- Sync SQLAlchemy with plain threads is easy to reason about.
- Server-side sessions rather than JWTs, so logout takes effect immediately.
- Rate limits live in Postgres, so they hold across workers without running Redis.
- Fraud checks run inside the transfer's transaction, so a payment and its alerts are saved together.

## Run it

### With Docker

```powershell
Copy-Item .env.example .env      # then set POSTGRES_PASSWORD (letters and digits only)
docker compose up --build        # app: http://localhost:5173   API docs: http://localhost:8000/api/docs
docker compose run --rm backend pytest
```

### Without Docker (Windows, PowerShell)

Needs Python 3.13, Node 22+ and PostgreSQL 16 on `localhost:5432`, with a `paisaflow` role that owns the
`paisaflow` and `paisaflow_test` databases.

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\alembic.exe upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload   # http://localhost:8000/api/docs

# second terminal
cd frontend
npm install
npm run dev                                                    # http://localhost:5173
```

## Demo data

One command creates five people with a month of history. The history includes payments that trip each
fraud rule, and one alert that has already been reviewed.

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli seed-demo --password choose-a-password
# Docker: docker compose run --rm backend python -m app.cli seed-demo --password choose-a-password
```

It prints the logins (`asha@`, `ravi@`, `meera@`, `kabir@example.com`, and `priya@example.com`, who is the
admin).

- **It needs an empty database.** The history is back-dated, so it only makes sense with nothing newer in
  the ledger. On a database you've already used, it refuses and changes nothing.
- **Fresh local database:** `psql -U postgres -c "CREATE DATABASE paisaflow_demo OWNER paisaflow;"`. Then
  point `DATABASE_URL` at it for that terminal and run `alembic upgrade head` before seeding.
- **It refuses to run when `APP_ENV=production`.**

To make an existing account an admin: `python -m app.cli make-admin you@example.com`. No API endpoint can
create an admin, on purpose.

## Tests and CI

| Suite | What it covers | Run |
|---|---|---|
| Backend (pytest, 199 tests, real Postgres) | DB constraints and triggers, migrations up and down, auth and CSRF, transfers and top-ups, idempotent replays and 409s, rate limits surviving rollbacks, fraud rules, admin separation of duties, 100 concurrent transfers with money conserved and no deadlocks, the demo seed | `pytest` |
| Frontend (Vitest, 50 tests) | money parsing and Indian formatting, chart axis steps, form validation timing | `npm test` |
| Static checks | TypeScript strict, ESLint (React hooks rules) | `npm run typecheck`, `npm run lint` |

[GitHub Actions](.github/workflows/ci.yml) runs on every push and pull request:
- the backend tests against a Postgres 16 service container;
- the frontend typecheck, lint, tests and build;
- a build of both production Docker images.

## Accessibility

Checked against WCAG 2.1 AA:
- **Automated scan:** axe-core on every screen, light and dark, phone and desktop. It reports 0 issues.
- **Layout:** no sideways scrolling at 320px. The app works at 200% browser text size and with the WCAG
  text-spacing overrides.
- **Keyboard:** a full keyboard-only run through the send flow, the phone menu, the filters and the admin tabs.
- **Screen readers:** focus moves to each new page's heading.
- **Colour:** the chart shows money in above the line and money out below it, so it doesn't depend on red
  and green alone.

Screen-reader testing was done through the browser's accessibility tree. It hasn't yet been tested with
NVDA or VoiceOver.

## Fraud flags

Transfers are **flagged, never blocked**. Thresholds are in `backend/app/core/config.py`:

| Rule | Fires when |
|---|---|
| `velocity` | the sender's 5th transfer within 60 seconds (and every one after it) |
| `large_amount` | one transfer of ₹50,000 or more |
| `large_new_receiver` | ₹10,000 or more to someone the sender has never paid before |

- Senders aren't told about flags, because that would show a fraudster where the thresholds are.
- An admin can't review an alert on their own payment.

## Security notes and known trade-offs

- **Sessions** live in the database. The browser holds a `__Host-` httpOnly cookie, and the DB stores only
  its SHA-256. Logout revokes the session on the server.
- **CSRF** is stopped by three layers:
  - SameSite=Lax cookies;
  - an Origin allowlist;
  - a double-submit token on every POST, PATCH and DELETE, login included.
- **Login rate limits:**
  - 5 attempts a minute per (IP, account);
  - 100 *failed* logins a minute per IP, so many users sharing one IP aren't blocked;
  - after 10 failed logins in 15 minutes, an account is "under attack": each IP gets 3 tries, with a cap of
    100 attempts for the account.

  **Trade-off, accepted:** an attacker can use up that cap and lock the owner out for 15 minutes. Real
  products add a CAPTCHA or an email unlock link at that point.
- **Signup reveals whether an email has an account** (`409 EMAIL_TAKEN`). "Send money by email" has to
  reveal whether a recipient exists anyway, like UPI showing the payee name. Per-IP signup limits and
  per-user transfer and preview limits slow down anyone checking emails this way.
- **Production:**
  - The app connects as a database role that can't TRUNCATE or rewrite money history.
  - Headers: CSP, HSTS, nosniff, frame-ancestors.

  See the [deployment guide](docs/DEPLOYMENT.md).

## Screenshots

| | |
|---|---|
| ![History with passbook running balances](docs/screenshots/history.png) | ![Review step of the send flow](docs/screenshots/send-review.png) |
| ![Admin: books balance check and fraud alerts](docs/screenshots/admin.png) | ![Dashboard in dark mode](docs/screenshots/dashboard-dark.png) |

<img src="docs/screenshots/phone-dashboard.png" alt="Dashboard on a phone" width="300">

## Project layout

```
backend/    FastAPI app (api/ routes, services/ business rules, models/, core/), Alembic migrations, pytest
frontend/   React + Vite app (pages/, components/, lib/ for the API client and money formatting)
docs/       deployment guide, least-privilege DB role, screenshots
.github/    CI workflow
```
