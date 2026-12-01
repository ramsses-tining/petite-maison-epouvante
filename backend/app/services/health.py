"""Fonctions simples liées à l'état de santé de l'API."""


def build_health_payload() -> dict[str, str]:
    """Construire la réponse renvoyée par la route de santé."""
    return {
        "status": "ok",
        "service": "petite-maison-epouvante-api",
    }
