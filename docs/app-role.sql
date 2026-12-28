-- Least-privilege database role for the running app (see docs/DEPLOYMENT.md).
--
-- Two roles:
--   paisaflow      owns the tables; used only to run migrations (alembic) and admin commands (app.cli).
--   paisaflow_app  what the web app connects as: it can read and write rows, but it can't change the
--                  schema, can't TRUNCATE (row triggers don't fire on TRUNCATE, so that would bypass the
--                  append-only ledger), and can't UPDATE or DELETE money history at all.
--
-- Run as the table owner (paisaflow) in the app's database, after `alembic upgrade head`.
-- Create the login role first, as a superuser:   CREATE ROLE paisaflow_app LOGIN PASSWORD '...';
-- Re-run this file after any migration that adds a table.

GRANT USAGE ON SCHEMA public TO paisaflow_app;

-- Money history: write once, read forever.
GRANT SELECT, INSERT ON transactions, ledger_entries TO paisaflow_app;
-- Accounts are created by sign-up; roles change only through app.cli, run as the owner.
GRANT SELECT, INSERT ON users TO paisaflow_app;
-- Balances, alert reviews and sessions change in place.
GRANT SELECT, INSERT, UPDATE ON wallets, fraud_alerts, sessions TO paisaflow_app;
-- Rate-limit counters are upserted and old windows are deleted.
GRANT SELECT, INSERT, UPDATE, DELETE ON rate_limit_buckets TO paisaflow_app;
-- New ids come from sequences.
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO paisaflow_app;
