# Deploying PaisaFlow

PaisaFlow uses demo money only, but it is built to be deployed the way a real wallet would be. This guide
covers a single-server deployment with Docker Compose. The same steps apply to any host that runs
containers and a managed Postgres.

## What runs

```
Internet ──HTTPS──> TLS proxy / platform load balancer
                        │ http
                        ▼
                  web (nginx :8080) ── serves the built React app
                        │ /api/*
                        ▼
                  backend (FastAPI, 2 workers :8000)
                        │
                        ▼
                  PostgreSQL 16
```

`docker-compose.prod.yml` starts `db`, `backend` and `web`. The browser only ever talks to one origin,
so cookies and the CSRF Origin check work without any CORS setup.

## 1. Settings

Copy `.env.example` to `.env` on the server and set at least:

| Variable | Value in production | Why |
|---|---|---|
| `POSTGRES_PASSWORD` | a long random value (letters and digits) | the database password; never commit it |
| `APP_ENV` | `production` (set by the compose file) | turns off demo-only helpers: the seed refuses to run |
| `ALLOWED_ORIGINS` | `["https://your-domain"]` | the CSRF Origin allowlist; anything else is refused |
| `TRUSTED_PROXY_COUNT` | `1` (set by the compose file) | nginx is the one proxy; rate limits use the address it adds |
| `LOG_LEVEL` | `INFO` | logs are JSON with a request ID per request |

If there is another proxy in front of nginx (a cloud load balancer), raise `TRUSTED_PROXY_COUNT` to the
number of proxies. Set it too high and clients can fake their IP to dodge rate limits.

## 2. HTTPS is required

Session and CSRF cookies are `__Host-` cookies with the `Secure` flag, so browsers only send them over
HTTPS (plain `http://localhost` is the one exception). Put a TLS-terminating proxy in front of port 8080:
your platform's load balancer, Caddy, or nginx with Let's Encrypt. The API sends
`Strict-Transport-Security` in production.

## 3. Database roles: the app does not own its tables

Use two roles:

- **`paisaflow`** owns the tables. Only migrations (`alembic upgrade head`) and admin commands
  (`python -m app.cli ...`) use it.
- **`paisaflow_app`** is what the running app connects as. [`app-role.sql`](app-role.sql) grants it
  exactly what the code needs:
  - `transactions` and `ledger_entries`: insert and read only.
  - `users`: insert and read only.
  - No `TRUNCATE` on anything. Postgres row triggers don't fire on TRUNCATE, so TRUNCATE would bypass the
    append-only ledger. The test suite uses TRUNCATE to reset its own database; production must not
    allow it.

```sql
-- as a superuser
CREATE ROLE paisaflow_app LOGIN PASSWORD '<long random>';
GRANT CONNECT ON DATABASE paisaflow TO paisaflow_app;
-- as the owner (paisaflow), after migrating; re-run after any migration that adds a table
\i docs/app-role.sql
```

Then point the backend's `DATABASE_URL` at `paisaflow_app`, and run migrations as a separate step with the
owner's URL. In `docker-compose.prod.yml` the backend migrates on start for simplicity. With two roles,
take `alembic upgrade head` out of its `command` and run it as a one-off job with the owner's URL.

This setup was checked against a real database. As `paisaflow_app`:
- sign-up, top-up, transfer, CSV export, log out and admin review all work;
- `TRUNCATE`, `UPDATE`/`DELETE` on money history, `UPDATE users SET role = 'admin'` and `DROP TABLE`
  are all refused.

## 4. Start it

```bash
docker compose -f docker-compose.prod.yml up -d --build
curl -fsS https://your-domain/api/health/ready     # {"status":"ready"} once the DB is reachable and migrated
```

- `/api/health`: the process is up (liveness).
- `/api/health/ready`: the database answers and is migrated (readiness). Point the load balancer's health
  check here.

## 5. First admin

No API can create an admin, on purpose. Sign up in the app, then on the server:

```bash
docker compose -f docker-compose.prod.yml exec backend python -m app.cli make-admin you@your-domain
```

The command writes an audit log line with the account and the operating-system user who ran it.

## 6. Demo data stays out of production

`python -m app.cli seed-demo` refuses to run when `APP_ENV=production`. It also refuses on any database that
already has transactions, so it can never mix fake history into real data. To show the demo publicly, run a
separate instance with its own empty database and `APP_ENV=development`.

## 7. Backups and upgrades

- Back up Postgres with `pg_dump` on a schedule and test a restore. The ledger is the source of truth;
  wallet balances can be rebuilt from it, and `/api/admin/stats` checks that they match.
- Upgrades: pull, migrate as the owner, then restart the backend. Migrations are additive and each has a
  working `downgrade()`.

## 8. Checklist

- [ ] HTTPS in front, and `ALLOWED_ORIGINS` set to the HTTPS origin
- [ ] `APP_ENV=production`, strong `POSTGRES_PASSWORD`, `.env` readable only by the deploy user
- [ ] App connects as `paisaflow_app` (no TRUNCATE, no ownership)
- [ ] `TRUSTED_PROXY_COUNT` matches the real number of proxies
- [ ] Health check on `/api/health/ready`
- [ ] Backups scheduled and a restore tested
- [ ] One admin created with `app.cli make-admin`
