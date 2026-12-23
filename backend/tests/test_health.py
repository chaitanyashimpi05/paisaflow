from fastapi.testclient import TestClient


def test_liveness(client: TestClient) -> None:
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}


def test_readiness_checks_database(client: TestClient) -> None:
    res = client.get("/api/health/ready")
    assert res.status_code == 200
    assert res.json() == {"status": "ready"}


def test_every_response_has_a_request_id(client: TestClient) -> None:
    res = client.get("/api/health")
    assert len(res.headers["x-request-id"]) >= 8


def test_safe_incoming_request_id_is_kept_and_unsafe_one_replaced(client: TestClient) -> None:
    assert client.get("/api/health", headers={"X-Request-ID": "abc-12345"}).headers["x-request-id"] == "abc-12345"
    unsafe = "bad id {injected}"
    replaced = client.get("/api/health", headers={"X-Request-ID": unsafe}).headers["x-request-id"]
    assert replaced != unsafe


def test_unknown_route_uses_standard_error_shape(client: TestClient) -> None:
    res = client.get("/api/does-not-exist")
    assert res.status_code == 404
    assert res.json() == {"error": {"code": "NOT_FOUND", "message": "Not Found", "details": None}}
