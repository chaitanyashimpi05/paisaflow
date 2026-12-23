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
```

## Project layout

- `backend/` contains FastAPI, SQLAlchemy 2, Alembic and the pytest tests
- `frontend/` contains React + Vite (added in phase 5)
