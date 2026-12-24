"""Helpers for driving the API like the real frontend does."""

from fastapi.testclient import TestClient

from app.core.cookies import CSRF_COOKIE, CSRF_HEADER

DEFAULT_PASSWORD = "correct-horse-42"


def csrf_headers(client: TestClient) -> dict[str, str]:
    """Copy the CSRF cookie into the header, like the frontend's fetch wrapper will. Fetches one if missing."""
    token = client.cookies.get(CSRF_COOKIE)
    if token is None:
        token = client.get("/api/auth/csrf").json()["csrf_token"]
    return {CSRF_HEADER: token}


def signup(client: TestClient, email: str, password: str = DEFAULT_PASSWORD, name: str = "Asha Rao"):
    return client.post(
        "/api/auth/signup",
        json={"name": name, "email": email, "password": password},
        headers=csrf_headers(client),
    )


def login(client: TestClient, email: str, password: str = DEFAULT_PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password}, headers=csrf_headers(client))


def logout(client: TestClient):
    return client.post("/api/auth/logout", headers=csrf_headers(client))
