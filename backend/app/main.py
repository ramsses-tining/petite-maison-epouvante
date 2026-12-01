"""Point d'entrée de l'API."""

from fastapi import FastAPI

from app.services.health import build_health_payload

app = FastAPI(
    title="La Petite Maison de l'Épouvante - API",
    description="API du prototype de plateforme e-commerce.",
    version="0.1.0",
)


@app.get(
    "/health",
    tags=["Santé"],
    summary="Vérifier que l'API répond",
)
def health_check() -> dict[str, str]:
    """Retourner un état de santé simple pour les contrôles techniques."""
    return build_health_payload()
