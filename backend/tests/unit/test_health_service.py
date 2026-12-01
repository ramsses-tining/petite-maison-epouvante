"""Tests unitaires du service de santé."""

from app.services.health import build_health_payload


def test_build_health_payload_returns_expected_values() -> None:
    result = build_health_payload()

    assert result == {
        "status": "ok",
        "service": "petite-maison-epouvante-api",
    }
