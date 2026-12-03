"""Tests des URL OIDC autorisées pour le client public Keycloak."""

import pytest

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
