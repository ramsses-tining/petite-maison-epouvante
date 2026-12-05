"""Tests de l'exposition Prometheus de l'API."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_metrics_endpoint_returns_prometheus_exposition() -> None:
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "text/plain" in response.headers["content-type"]
    assert "# HELP http_requests_total" in response.text
    assert "# TYPE http_requests_total counter" in response.text


def test_health_route_is_excluded_from_business_request_metrics() -> None:
    client.get("/health")
    response = client.get("/metrics")

    assert response.status_code == 200
    assert 'handler="/health"' not in response.text
    assert 'handler="/metrics"' not in response.text


def test_http_metrics_keep_exact_authentication_status_codes() -> None:
    response = client.get("/auth/me")

    assert response.status_code == 401

    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert 'handler="/auth/me"' in metrics.text
    assert 'status="401"' in metrics.text


def test_http_metrics_do_not_expose_user_identifiers() -> None:
    client.get("/auth/me")
    response = client.get("/metrics")

    assert response.status_code == 200
    assert "username=" not in response.text
    assert "email=" not in response.text
    assert "session=" not in response.text
    assert "access_token=" not in response.text

