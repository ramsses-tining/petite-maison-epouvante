"""Tests de l'authentification OIDC et des permissions par rôle."""

from collections.abc import Callable
from time import time
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.security import oidc
from app.security.oidc import AuthenticatedUser, require_realm_roles

TEST_ISSUER = "https://identity.example.test/realms/pme"
TEST_AUDIENCE = "pme-api"


@pytest.fixture
def client() -> TestClient:
    """Créer un client HTTP pour l'API."""
    return TestClient(app)


@pytest.fixture
def token_factory(monkeypatch: pytest.MonkeyPatch) -> Callable[..., str]:
    """Signer des JWT de test et substituer le fournisseur JWKS distant."""
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key()

    fake_jwks = SimpleNamespace(
        get_signing_key_from_jwt=lambda _token: SimpleNamespace(key=public_key)
    )
    monkeypatch.setattr(oidc, "get_jwks_client", lambda: fake_jwks)
    monkeypatch.setenv("OIDC_ISSUER_URL", TEST_ISSUER)
    monkeypatch.setenv("OIDC_AUDIENCE", TEST_AUDIENCE)

    def create_token(**overrides: object) -> str:
        now = int(time())
        claims: dict[str, object] = {
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "sub": "user-123",
            "iat": now,
            "exp": now + 300,
            "preferred_username": "client-demo",
            "email": "client@example.test",
            "realm_access": {"roles": ["customer"]},
        }
        claims.update(overrides)
        return jwt.encode(
            claims,
            private_key,
            algorithm="RS256",
            headers={"kid": "test-key"},
        )

    return create_token


def test_auth_me_requires_a_bearer_token(client: TestClient) -> None:
    response = client.get("/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_auth_me_returns_the_verified_identity_and_realm_roles(
    client: TestClient,
    token_factory: Callable[..., str],
) -> None:
    token = token_factory(realm_access={"roles": ["customer", "store_manager"]})

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "subject": "user-123",
        "username": "client-demo",
        "email": "client@example.test",
        "roles": ["customer", "store_manager"],
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"iss": "https://identity.example.test/realms/other"},
        {"aud": "another-api"},
        {"exp": int(time()) - 60},
    ],
    ids=["mauvais-emetteur", "mauvaise-audience", "jeton-expire"],
)
def test_auth_me_rejects_invalid_claims(
    client: TestClient,
    token_factory: Callable[..., str],
    overrides: dict[str, object],
) -> None:
    token = token_factory(**overrides)

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_auth_me_rejects_a_token_with_an_invalid_signature(
    client: TestClient,
    token_factory: Callable[..., str],
) -> None:
    token_factory()
    other_private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    now = int(time())
    invalid_token = jwt.encode(
        {
            "iss": TEST_ISSUER,
            "aud": TEST_AUDIENCE,
            "sub": "user-123",
            "iat": now,
            "exp": now + 300,
        },
        other_private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {invalid_token}"},
    )

    assert response.status_code == 401


def test_role_guard_rejects_a_user_without_the_required_role() -> None:
    guard = require_realm_roles("admin")
    current_user = AuthenticatedUser(subject="user-123", roles=["customer"])

    with pytest.raises(HTTPException) as error:
        guard(current_user)

    assert error.value.status_code == 403


def test_role_guard_accepts_a_user_with_one_of_the_required_roles() -> None:
    guard = require_realm_roles("admin", "store_manager")
    current_user = AuthenticatedUser(subject="user-123", roles=["store_manager"])

    assert guard(current_user) == current_user
