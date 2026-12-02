"""Routes liées à l'identité de l'utilisateur connecté."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.security.oidc import AuthenticatedUser, get_current_user

router = APIRouter(prefix="/auth", tags=["Authentification"])


@router.get(
    "/me",
    response_model=AuthenticatedUser,
    summary="Consulter l'identité de l'utilisateur connecté",
)
def read_current_user(
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> AuthenticatedUser:
    """Retourner le sujet OIDC, le nom d'utilisateur et les rôles du realm."""
    return current_user
