"""Tests du provisionnement OIDC et des origines autorisées dans Keycloak."""

import io
from urllib.error import HTTPError, URLError

import pytest

from app.ops import keycloak_client_config as config
from app.ops.keycloak_client_config import build_client_settings


def test_origin_normalizes_root_url() -> None:
    assert (
        config._origin(" https://keycloak.example.test/ ", "URL") == "https://keycloak.example.test"
    )


@pytest.mark.parametrize(
    "value",
    [
        "https://example.test/path",
        "https://example.test?next=/",
        "https://example.test#fragment",
        "javascript:alert(1)",
        "http://user:password@example.test",
        "",
    ],
)
def test_origin_rejects_non_root_urls(value: str) -> None:
    with pytest.raises(ValueError, match="URL"):
        config._origin(value, "URL")


def test_build_client_settings_uses_exact_codespaces_redirect_uris() -> None:
    settings = build_client_settings(
        "https://codespace-5173.app.github.dev",
        "https://codespace-8000.app.github.dev",
    )

    assert settings["redirectUris"] == [
        "http://localhost:5173/",
        "http://127.0.0.1:5173/",
        "http://localhost:5173/silent-check-sso.html",
        "http://127.0.0.1:5173/silent-check-sso.html",
        "http://localhost:8000/docs/oauth2-redirect",
        "http://127.0.0.1:8000/docs/oauth2-redirect",
        "https://codespace-5173.app.github.dev/",
        "https://codespace-5173.app.github.dev/silent-check-sso.html",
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


def test_build_client_settings_uses_shared_traefik_origin_for_k3d_codespaces() -> None:
    settings = build_client_settings(
        "https://codespace-18765.app.github.dev",
        "https://codespace-8000.app.github.dev",
    )

    assert settings["redirectUris"] == [
        "http://localhost:5173/",
        "http://127.0.0.1:5173/",
        "http://localhost:5173/silent-check-sso.html",
        "http://127.0.0.1:5173/silent-check-sso.html",
        "http://localhost:8000/docs/oauth2-redirect",
        "http://127.0.0.1:8000/docs/oauth2-redirect",
        "https://codespace-18765.app.github.dev/",
        "https://codespace-18765.app.github.dev/silent-check-sso.html",
        "https://codespace-8000.app.github.dev/docs/oauth2-redirect",
    ]
    assert settings["webOrigins"] == [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        "https://codespace-18765.app.github.dev",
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


def test_configure_admin_console_origin_preserves_settings_and_verifies_write(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACES", "true")
    expected_origin = "https://codespace-8081.app.github.dev"
    proxy_origin = "http://localhost:8081"
    stored = {
        "id": "console-id",
        "webOrigins": ["https://existing.example.test", expected_origin, proxy_origin],
        "redirectUris": ["https://existing.example.test/*"],
    }
    responses = [
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {
            "id": "console-id",
            "webOrigins": ["https://existing.example.test"],
            "redirectUris": ["https://existing.example.test/*"],
        },
        {},
        stored,
    ]
    calls = []

    def fake_request_json(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(config, "_request_json", fake_request_json)
    origins = config.configure_admin_console_origin(
        "http://keycloak:8080", "token", expected_origin
    )

    assert origins == ["https://existing.example.test", expected_origin, proxy_origin]
    assert calls[-2][1]["payload"]["redirectUris"] == ["https://existing.example.test/*"]
    assert calls[-2][1]["payload"]["webOrigins"] == origins
    assert calls[-2][1]["expected_status"] == (204,)
    assert calls[-1][1].get("method", "GET") == "GET"


def test_configure_admin_console_origin_accepts_existing_origin_without_duplicate(
    monkeypatch,
) -> None:
    monkeypatch.setenv("CODESPACES", "false")
    origin = "https://codespace-8081.app.github.dev"
    responses = [
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {"id": "console-id", "webOrigins": [origin]},
        {},
        {"id": "console-id", "webOrigins": [origin]},
    ]
    monkeypatch.setattr(config, "_request_json", lambda *args, **kwargs: responses.pop(0))
    result = config.configure_admin_console_origin("http://keycloak:8080", "token", origin)
    assert result == [origin]


def test_configure_admin_console_origin_replaces_invalid_web_origins_type(
    monkeypatch,
) -> None:
    monkeypatch.setenv("CODESPACES", "false")
    origin = "https://codespace-8081.app.github.dev"
    calls = []
    responses = [
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {"id": "console-id", "webOrigins": None, "redirectUris": ["https://keep.test/*"]},
        {},
        {"id": "console-id", "webOrigins": [origin]},
    ]

    def fake_request_json(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(config, "_request_json", fake_request_json)
    assert config.configure_admin_console_origin("http://keycloak:8080", "token", origin) == [
        origin
    ]
    assert calls[-2][1]["payload"]["redirectUris"] == ["https://keep.test/*"]


def test_configure_admin_console_origin_fails_when_keycloak_does_not_persist_origin(
    monkeypatch,
) -> None:
    monkeypatch.setenv("CODESPACES", "false")
    origin = "https://codespace-8081.app.github.dev"
    responses = [
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {"id": "console-id", "webOrigins": []},
        {},
        {"id": "console-id", "webOrigins": []},
    ]
    monkeypatch.setattr(config, "_request_json", lambda *args, **kwargs: responses.pop(0))
    with pytest.raises(RuntimeError, match="n'a pas persisté"):
        config.configure_admin_console_origin("http://keycloak:8080", "token", origin)


def test_configure_admin_console_origin_adds_codespaces_proxy_origin(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACES", "true")
    origin = "https://codespace-8081.app.github.dev"
    proxy_origin = "http://localhost:8081"
    calls = []
    responses = [
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {"id": "console-id", "webOrigins": ["+"]},
        {},
        {"id": "console-id", "webOrigins": ["+", origin, proxy_origin]},
    ]

    def fake_request_json(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(config, "_request_json", fake_request_json)
    result = config.configure_admin_console_origin("http://keycloak:8080", "token", origin)

    assert result == ["+", origin, proxy_origin]
    assert calls[-2][1]["payload"]["webOrigins"] == ["+", origin, proxy_origin]


def test_configure_admin_console_origin_rejects_missing_client(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACES", "false")
    monkeypatch.setattr(config, "_request_json", lambda *args, **kwargs: [])
    with pytest.raises(RuntimeError, match="security-admin-console"):
        config.configure_admin_console_origin(
            "http://keycloak:8080", "token", "https://codespace-8081.app.github.dev"
        )


class FakeResponse:
    def __init__(self, status: int, body: bytes) -> None:
        self.status = status
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self) -> bytes:
        return self.body


def test_request_sends_form_and_bearer_token(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        captured["timeout"] = timeout
        return FakeResponse(201, b"created")

    monkeypatch.setattr(config, "urlopen", fake_urlopen)
    status, body = config._request(
        "http://keycloak/token",
        method="POST",
        form={"grant_type": "password", "username": "admin"},
        access_token="test-token",
    )
    request = captured["request"]
    assert status == 201
    assert body == b"created"
    assert request.get_method() == "POST"
    assert request.get_header("Content-type") == "application/x-www-form-urlencoded"
    assert request.get_header("Authorization") == "Bearer test-token"
    assert request.data == b"grant_type=password&username=admin"
    assert captured["timeout"] == config.TIMEOUT_SECONDS


def test_request_sends_json_payload(monkeypatch) -> None:
    captured = {}

    def fake_urlopen(request, timeout):
        captured["request"] = request
        return FakeResponse(200, b"{}")

    monkeypatch.setattr(config, "urlopen", fake_urlopen)
    status, body = config._request(
        "http://keycloak/clients",
        method="PUT",
        payload={"enabled": True},
    )
    assert status == 200
    assert body == b"{}"
    assert captured["request"].get_header("Content-type") == "application/json"


def test_request_returns_http_error_body(monkeypatch) -> None:
    def fake_urlopen(*_args, **_kwargs):
        raise HTTPError("http://keycloak", 403, "Forbidden", hdrs=None, fp=io.BytesIO(b"denied"))

    monkeypatch.setattr(config, "urlopen", fake_urlopen)
    assert config._request("http://keycloak") == (403, b"denied")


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


def test_request_json_parses_json_and_empty_body(monkeypatch) -> None:
    monkeypatch.setattr(config, "_request", lambda *args, **kwargs: (200, b'{"ok":true}'))
    assert config._request_json("http://keycloak/clients") == {"ok": True}
    monkeypatch.setattr(config, "_request", lambda *args, **kwargs: (204, b""))
    assert config._request_json("http://keycloak/clients", expected_status=(204,)) == {}


def test_wait_for_keycloak_returns_when_ready(monkeypatch) -> None:
    monkeypatch.setattr(config, "_request", lambda *args, **kwargs: (200, b""))
    config.wait_for_keycloak("http://keycloak:9000")


def test_wait_for_keycloak_retries_http_and_url_errors(monkeypatch) -> None:
    responses = iter([(503, b""), URLError("temporary network issue"), (200, b"")])

    def fake_request(*_args, **_kwargs):
        result = next(responses)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(config, "_request", fake_request)
    monkeypatch.setattr(config.time, "sleep", lambda _seconds: None)
    config.wait_for_keycloak("http://keycloak:9000")


def test_wait_for_keycloak_times_out(monkeypatch) -> None:
    monkeypatch.setattr(config, "READY_TIMEOUT_SECONDS", 0)
    with pytest.raises(RuntimeError, match="aucune réponse"):
        config.wait_for_keycloak("http://keycloak:9000")


def test_admin_token_requires_access_token(monkeypatch) -> None:
    monkeypatch.setattr(config, "_request_json", lambda *args, **kwargs: {})
    with pytest.raises(RuntimeError, match="jeton administrateur"):
        config._admin_token("http://keycloak:8080", "admin", "password")


def test_admin_token_returns_access_token(monkeypatch) -> None:
    monkeypatch.setattr(
        config,
        "_request_json",
        lambda *args, **kwargs: {"access_token": "admin-access-token"},
    )
    assert config._admin_token("http://keycloak:8080", "admin", "password") == "admin-access-token"


def _patch_client_bootstrap(monkeypatch, responses):
    calls = []

    def fake_request_json(url, **kwargs):
        calls.append((url, kwargs))
        return responses.pop(0)

    monkeypatch.setattr(config, "wait_for_keycloak", lambda _url: None)
    monkeypatch.setattr(config, "_admin_token", lambda *_args: "admin-token")
    monkeypatch.setattr(config, "_request_json", fake_request_json)
    return calls


def _configure_client_arguments():
    return {
        "internal_url": "http://keycloak:8080",
        "management_url": "http://keycloak:9000",
        "admin_username": "admin",
        "admin_password": "password",
        "frontend_url": "https://codespace-5173.app.github.dev",
        "api_url": "https://codespace-8000.app.github.dev",
        "keycloak_public_url": "https://codespace-8081.app.github.dev",
    }


def test_configure_client_provisions_both_clients(monkeypatch) -> None:
    monkeypatch.setenv("CODESPACES", "true")
    responses = [
        [{"clientId": "pme-web", "id": "pme-id"}],
        {"id": "pme-id", "publicClient": True, "standardFlowEnabled": True, "attributes": None},
        {},
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {"id": "console-id", "webOrigins": []},
        {},
        {
            "id": "console-id",
            "webOrigins": [
                "https://codespace-8081.app.github.dev",
                "http://localhost:8081",
            ],
        },
    ]
    calls = _patch_client_bootstrap(monkeypatch, responses)
    result = config.configure_client(**_configure_client_arguments())
    assert result["webOrigins"][-2:] == [
        "https://codespace-5173.app.github.dev",
        "https://codespace-8000.app.github.dev",
    ]
    assert calls[2][1]["payload"]["attributes"]["pkce.code.challenge.method"] == "S256"
    assert calls[-2][1]["payload"]["webOrigins"] == [
        "https://codespace-8081.app.github.dev",
        "http://localhost:8081",
    ]


def test_configure_client_uses_private_admin_url_when_public_oidc_uses_traefik(
    monkeypatch,
) -> None:
    monkeypatch.setenv("CODESPACES", "true")
    responses = [
        [{"clientId": "pme-web", "id": "pme-id"}],
        {"id": "pme-id", "publicClient": True, "standardFlowEnabled": True, "attributes": {}},
        {},
        [{"clientId": "security-admin-console", "id": "console-id"}],
        {"id": "console-id", "webOrigins": []},
        {},
        {
            "id": "console-id",
            "webOrigins": [
                "https://codespace-8081.app.github.dev",
                "http://localhost:8081",
            ],
        },
    ]
    calls = _patch_client_bootstrap(monkeypatch, responses)
    arguments = _configure_client_arguments()
    arguments["keycloak_public_url"] = "https://codespace-18765.app.github.dev"
    arguments["keycloak_admin_url"] = "https://codespace-8081.app.github.dev"

    config.configure_client(**arguments)

    console_update = calls[-2][1]["payload"]
    assert console_update["webOrigins"] == [
        "https://codespace-8081.app.github.dev",
        "http://localhost:8081",
    ]


def test_configure_client_rejects_missing_pme_client(monkeypatch) -> None:
    _patch_client_bootstrap(monkeypatch, [[]])
    with pytest.raises(RuntimeError, match="pme-web"):
        config.configure_client(**_configure_client_arguments())


def test_configure_client_rejects_confidential_client(monkeypatch) -> None:
    _patch_client_bootstrap(
        monkeypatch,
        [
            [{"clientId": "pme-web", "id": "pme-id"}],
            {"id": "pme-id", "publicClient": False, "standardFlowEnabled": True},
        ],
    )
    with pytest.raises(RuntimeError, match="client OIDC public"):
        config.configure_client(**_configure_client_arguments())


def test_configure_client_rejects_disabled_standard_flow(monkeypatch) -> None:
    _patch_client_bootstrap(
        monkeypatch,
        [
            [{"clientId": "pme-web", "id": "pme-id"}],
            {"id": "pme-id", "publicClient": True, "standardFlowEnabled": False},
        ],
    )
    with pytest.raises(RuntimeError, match="Authorization Code"):
        config.configure_client(**_configure_client_arguments())


def _set_main_environment(monkeypatch) -> None:
    monkeypatch.setenv("KEYCLOAK_ADMIN_PASSWORD", "test-password")
    monkeypatch.setenv("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080")
    monkeypatch.setenv("KEYCLOAK_MANAGEMENT_URL", "http://keycloak:9000")
    monkeypatch.setenv("KEYCLOAK_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("FRONTEND_PUBLIC_URL", "http://localhost:5173")
    monkeypatch.setenv("API_PUBLIC_URL", "http://localhost:8000")
    monkeypatch.setenv("KEYCLOAK_PUBLIC_URL", "http://localhost:8081")


def test_main_calls_configure_client(monkeypatch) -> None:
    _set_main_environment(monkeypatch)
    calls = []
    monkeypatch.setattr(config, "configure_client", lambda **kwargs: calls.append(kwargs))
    assert config.main() == 0
    assert calls[0]["keycloak_public_url"] == "http://localhost:8081"


def test_main_handles_missing_admin_password(monkeypatch) -> None:
    _set_main_environment(monkeypatch)
    monkeypatch.delenv("KEYCLOAK_ADMIN_PASSWORD")
    assert config.main() == 1


def test_main_handles_configuration_error(monkeypatch) -> None:
    _set_main_environment(monkeypatch)

    def fail_configuration(**_kwargs):
        raise RuntimeError("configuration failed")

    monkeypatch.setattr(config, "configure_client", fail_configuration)
    assert config.main() == 1
