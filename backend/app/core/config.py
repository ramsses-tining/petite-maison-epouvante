"""Configuration centralisée des accès à l'application."""

from os import environ

from sqlalchemy import URL


def get_database_url() -> URL:
    """Construire l'URL PostgreSQL, avec TLS facultatif selon l'environnement."""
    tls_parameters = (
        ("sslmode", "POSTGRES_SSLMODE"),
        ("sslrootcert", "POSTGRES_SSLROOTCERT"),
        ("sslcert", "POSTGRES_SSLCERT"),
        ("sslkey", "POSTGRES_SSLKEY"),
    )
    query: dict[str, str] = {}
    for parameter, environment_variable in tls_parameters:
        value = environ.get(environment_variable)
        if value:
            query[parameter] = value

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
        query=query,
    )


def get_oidc_issuer_url() -> str:
    """Retourner l'émetteur OIDC configuré pour le realm PME."""
    return environ.get(
        "OIDC_ISSUER_URL",
        "http://localhost:8081/realms/pme",
    ).rstrip("/")


def get_oidc_jwks_url() -> str:
    """Retourner l'URL interne des clés publiques JWKS de Keycloak."""
    return environ.get(
        "OIDC_JWKS_URL",
        "http://keycloak:8080/realms/pme/protocol/openid-connect/certs",
    )


def get_oidc_audience() -> str:
    """Retourner l'audience attendue par l'API."""
    return environ.get("OIDC_AUDIENCE", "pme-api")


def get_oidc_client_id() -> str:
    """Retourner l'identifiant du client public utilisé par Swagger UI."""
    return environ.get("OIDC_CLIENT_ID", "pme-web")
