"""Point d'entrée de l'API."""

from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, status
from prometheus_fastapi_instrumentator import Instrumentator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.routes.admin import router as admin_router
from app.api.routes.auth import router as auth_router
from app.api.routes.orders import router as orders_router
from app.api.routes.products import router as products_router
from app.api.routes.stores import router as stores_router
from app.core.config import get_oidc_client_id
from app.db.session import get_db
from app.services.health import build_health_payload

app = FastAPI(
    title="La Petite Maison de l'Épouvante - API",
    description="API du prototype de plateforme e-commerce.",
    version="0.1.0",
    swagger_ui_init_oauth={
        "clientId": get_oidc_client_id(),
        "usePkceWithAuthorizationCodeGrant": True,
    },
)

app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(products_router)
app.include_router(orders_router)
app.include_router(stores_router)


# Les métriques utilisent les routes FastAPI normalisées comme labels.
# Aucun identifiant client, jeton ou paramètre libre n'est collecté.
Instrumentator(
    # Conserver les codes HTTP exacts (401/403/429/5xx) pour les dashboards sécurité.
    # La cardinalité reste bornée par les statuts HTTP normalisés, sans donnée utilisateur.
    should_group_status_codes=False,
    should_ignore_untemplated=True,
    should_instrument_requests_inprogress=True,
    excluded_handlers=["/metrics", "/health", "/ready"],
).instrument(app).expose(
    app,
    endpoint="/metrics",
    include_in_schema=False,
)


@app.get(
    "/health",
    tags=["Santé"],
    summary="Vérifier que l'API répond",
)
def health_check() -> dict[str, str]:
    """Retourner un état de santé simple pour les contrôles techniques."""
    return build_health_payload()


@app.get(
    "/ready",
    tags=["Santé"],
    summary="Vérifier que l'API peut accéder à PostgreSQL",
)
def readiness_check(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """Vérifier la connexion à la base avant de déclarer l'API prête."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="La base de données n'est pas disponible.",
        ) from exc

    return {"status": "ok", "database": "ok"}
