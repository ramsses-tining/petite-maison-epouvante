"""Tests des URL OIDC autorisées pour le client public Keycloak."""

import pytest

from app.ops import keycloak_client_config as config
from app.ops.keycloak_client_config import build_client_settings


def test_build_client_settings_uses_exact_codespaces_redirect_uris() -> None:
    settings = build_client_settings(
        "https://codespace-5173.app.github.dev",
        "https://codespace-8000.app.github.dev",
    )

    assert settings["redirectUris"] == [
        "http://localhost:5173/",
        "http://127.0.0.1:5173/",
        "http://localhost:8000/docs/oauth2-redirect",
        "http://127.0.0.1:8000/docs/oauth2-redirect",
        "https://codespace-5173.app.github.dev/",
        "https://codespace-8000.app.github.dev/docs/oauth2-redirect",
    ]
    assert settings["webOrigins"] == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "https://codespace-5173.app.github.dev",
        "https://codespace-8000.app.github.dev",
    ]
    assert all("*" not in uri for uri in settings["redirectUris"])


def test_build_client_settings_keeps_local_defaults() -> None:
    settings = build_client_settings("http://localhost:5173", "http://localhost:8000")

    assert settings["redirectUris"].count("http://localhost:5173/") == 1
    assert settings["redirectUris"].count("http://localhost:8000/docs/oauth2-redirect") == 1
    assert settings["webOrigins"].count("http://localhost:5173") == 1


@pytest.mark.parametrize(
    "frontend_url,api_url",
    [
        ("https://example.test/path", "https://api.example.test"),
        ("https://example.test?next=/", "https://api.example.test"),
        ("javascript:alert(1)", "https://api.example.test"),
        ("https://example.test", "http://user:password@localhost:8000"),
    ],
)
def test_build_client_settings_rejects_non_root_urls(
    frontend_url: str,
    api_url: str,
) -> None:
    with pytest.raises(ValueError):
        build_client_settings(frontend_url, api_url)


def test_configure_admin_console_origin_preserves_settings(monkeypatch) -> None:
    responses = [
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {
            "id": "console-id",
            "webOrigins": ["https://existing.example.test"],
            "redirectUris": ["https://existing.example.test/*"],
        },
        {},
    ]
    calls = []

    def fake_request_json(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(config, "_request_json", fake_request_json)
    origins = config.configure_admin_console_origin(
        "http://keycloak:8080", "token", "https://codespace-8081.app.github.dev"
    )
    assert origins == [
        "https://existing.example.test",
        "https://codespace-8081.app.github.dev",
    ]
    assert calls[-1][1]["payload"]["redirectUris"] == ["https://existing.example.test/*"]
    assert calls[-1][1]["payload"]["webOrigins"] == origins
    assert calls[-1][1]["expected_status"] == (204,)


def test_configure_admin_console_origin_rejects_missing_client(monkeypatch) -> None:
    monkeypatch.setattr(config, "_request_json", lambda *args, **kwargs: [])
    with pytest.raises(RuntimeError, match="security-admin-console"):
        config.configure_admin_console_origin(
            "http://keycloak:8080", "token", "https://codespace-8081.app.github.dev"
        )


def test_configure_client_provisions_both_clients(monkeypatch) -> None:
    responses = [
        [{"clientId": "pme-web", "id": "pme-id"}],
        {"id": "pme-id", "publicClient": True, "standardFlowEnabled": True, "attributes": {}},
        {},
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {"id": "console-id", "webOrigins": []},
        {},
    ]
    calls = []

    def fake_request_json(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(config, "wait_for_keycloak", lambda _url: None)
    monkeypatch.setattr(config, "_admin_token", lambda *_args: "admin-token")
    monkeypatch.setattr(config, "_request_json", fake_request_json)
    result = config.configure_client(
        internal_url="http://keycloak:8080",
        management_url="http://keycloak:9000",
        admin_username="admin",
        admin_password="password",
        frontend_url="https://codespace-5173.app.github.dev",
        api_url="https://codespace-8000.app.github.dev",
        keycloak_public_url="https://codespace-8081.app.github.dev",
    )
    assert result["webOrigins"][-2:] == [
        "https://codespace-5173.app.github.dev",
        "https://codespace-8000.app.github.dev",
    ]
    assert calls[2][1]["payload"]["attributes"]["pkce.code.challenge.method"] == "S256"
    assert calls[-1][1]["payload"]["webOrigins"] == ["https://codespace-8081.app.github.dev"]


def test_request_json_rejects_invalid_status_and_json(monkeypatch) -> None:
    monkeypatch.setattr(
        config,
        "_request",
        lambda *args, **kwargs: (403, b'{"error":"Invalid origin"}'),
    )
    with pytest.raises(RuntimeError, match="HTTP 403"):
        config._request_json("http://keycloak/token")
    monkeypatch.setattr(config, "_request", lambda *args, **kwargs: (200, b"not-json"))
    with pytest.raises(RuntimeError, match="JSON invalide"):
        config._request_json("http://keycloak/clients")


def test_admin_token_requires_access_token(monkeypatch) -> None:
    monkeypatch.setattr(config, "_request_json", lambda *args, **kwargs: {})
    with pytest.raises(RuntimeError, match="jeton administrateur"):
        config._admin_token("http://keycloak:8080", "admin", "password")


def test_wait_for_keycloak_returns_when_ready(monkeypatch) -> None:
    monkeypatch.setattr(config, "_request", lambda *args, **kwargs: (200, b""))
    config.wait_for_keycloak("http://keycloak:9000")
