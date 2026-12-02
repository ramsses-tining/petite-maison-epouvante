"""Authentification OpenID Connect et contrôle des rôles du realm."""

import logging
from collections.abc import Callable
from functools import lru_cache
from typing import Annotated, Any

import jwt
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import OAuth2AuthorizationCodeBearer
from jwt import PyJWKClient
from jwt.exceptions import PyJWKClientError, PyJWTError
from pydantic import BaseModel, Field

from app.core.config import (
    get_oidc_audience,
    get_oidc_issuer_url,
    get_oidc_jwks_url,
)

logger = logging.getLogger(__name__)


oauth2_scheme = OAuth2AuthorizationCodeBearer(
    authorizationUrl=f"{get_oidc_issuer_url()}/protocol/openid-connect/auth",
    tokenUrl=f"{get_oidc_issuer_url()}/protocol/openid-connect/token",
    scopes={"openid": "Authentification OpenID Connect"},
    auto_error=False,
)


class AuthenticatedUser(BaseModel):
    """Identité et rôles extraits d'un jeton d'accès vérifié."""

    subject: str
    username: str | None = None
    email: str | None = None
    roles: list[str] = Field(default_factory=list)


@lru_cache(maxsize=1)
def get_jwks_client() -> PyJWKClient:
    """Créer un client JWKS et conserver son cache pendant la vie du processus."""
    return PyJWKClient(
        get_oidc_jwks_url(),
        cache_keys=True,
        max_cached_keys=16,
        cache_jwk_set=True,
        lifespan=300,
        timeout=5,
    )


def _unauthorized(detail: str = "Jeton d'accès invalide ou expiré.") -> HTTPException:
    """Construire une réponse 401 sans divulguer le détail de la validation."""
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def decode_access_token(token: str) -> dict[str, Any]:
    """Vérifier signature, algorithme, émetteur, audience et claims obligatoires."""
    try:
        signing_key = get_jwks_client().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=get_oidc_audience(),
            issuer=get_oidc_issuer_url(),
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except (PyJWTError, PyJWKClientError, OSError, TimeoutError, ValueError) as exc:
        logger.warning(
            "Échec de validation du jeton OIDC (%s): %s",
            type(exc).__name__,
            exc,
        )
        raise _unauthorized() from exc

    return claims


def get_current_user(
    token: Annotated[
        str | None,
        Security(oauth2_scheme, scopes=["openid"]),
    ],
) -> AuthenticatedUser:
    """Retourner l'identité associée au jeton Bearer de la requête."""
    if token is None:
        raise _unauthorized("Authentification requise.")

    claims = decode_access_token(token)
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise _unauthorized()

    realm_access = claims.get("realm_access")
    raw_roles = realm_access.get("roles", []) if isinstance(realm_access, dict) else []
    roles = sorted({role for role in raw_roles if isinstance(role, str)})

    username = claims.get("preferred_username")
    email = claims.get("email")

    return AuthenticatedUser(
        subject=subject,
        username=username if isinstance(username, str) else None,
        email=email if isinstance(email, str) else None,
        roles=roles,
    )


def require_realm_roles(*required_roles: str) -> Callable[..., AuthenticatedUser]:
    """Créer une dépendance qui autorise un utilisateur possédant au moins un rôle."""

    def check_roles(
        current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    ) -> AuthenticatedUser:
        if not set(required_roles).intersection(current_user.roles):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Vous ne disposez pas des droits nécessaires.",
            )
        return current_user

    return check_roles
