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


def test_health_and_readiness_routes_are_not_counted_as_business_requests() -> None:
    client.get("/health")
    client.get("/ready", headers={"X-Test-Only": "true"})
    response = client.get("/metrics")

    assert response.status_code == 200
    assert 'handler="/health"' not in response.text
    assert 'handler="/ready"' not in response.text
    assert 'handler="/metrics"' not in response.text
