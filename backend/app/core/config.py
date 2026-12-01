"""Configuration centralisée des accès à l'application."""

from os import environ

from sqlalchemy import URL


def get_database_url() -> URL:
    """Construire l'URL PostgreSQL depuis les variables d'environnement."""
    return URL.create(
        drivername="postgresql+psycopg",
        username=environ.get("POSTGRES_USER", "pme_app"),
        password=environ.get(
            "POSTGRES_PASSWORD",
            "local-dev-only-change-this-password",
        ),
        host=environ.get("POSTGRES_HOST", "db"),
        port=int(environ.get("POSTGRES_PORT", "5432")),
        database=environ.get("POSTGRES_DB", "petite_maison"),
    )
