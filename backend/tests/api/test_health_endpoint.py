"""Tests du contrat HTTP de la route de santé."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint_returns_http_200() -> None:
    response = client.get("/health")

    assert response.status_code == 200


def test_health_endpoint_returns_expected_payload() -> None:
    response = client.get("/health")

    assert response.json() == {
        "status": "ok",
        "service": "petite-maison-epouvante-api",
    }
