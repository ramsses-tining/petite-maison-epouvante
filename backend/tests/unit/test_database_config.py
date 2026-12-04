"""Tests de la configuration de connexion PostgreSQL."""

from app.core.config import get_database_url


def test_database_url_uses_environment_variables(monkeypatch) -> None:
    monkeypatch.setenv("POSTGRES_HOST", "database.example")
    monkeypatch.setenv("POSTGRES_PORT", "5544")
    monkeypatch.setenv("POSTGRES_DB", "test_database")
    monkeypatch.setenv("POSTGRES_USER", "test_user")
    monkeypatch.setenv("POSTGRES_PASSWORD", "a password with symbols !")

    url = get_database_url()

    assert url.drivername == "postgresql+psycopg"
    assert url.host == "database.example"
    assert url.port == 5544
    assert url.database == "test_database"
    assert url.username == "test_user"
    assert url.password == "a password with symbols !"


def test_database_url_omits_tls_when_not_configured(monkeypatch) -> None:
    for variable in (
        "POSTGRES_SSLMODE",
        "POSTGRES_SSLROOTCERT",
        "POSTGRES_SSLCERT",
        "POSTGRES_SSLKEY",
    ):
        monkeypatch.delenv(variable, raising=False)

    assert get_database_url().query == {}


def test_database_url_includes_optional_tls_parameters(monkeypatch) -> None:
    expected = {
        "sslmode": "verify-full",
        "sslrootcert": "/run/secrets/postgres-mtls/ca.crt",
        "sslcert": "/run/secrets/postgres-mtls/api-client.crt",
        "sslkey": "/run/secrets/postgres-mtls/api-client.key",
    }
    environment_variables = {
        "sslmode": "POSTGRES_SSLMODE",
        "sslrootcert": "POSTGRES_SSLROOTCERT",
        "sslcert": "POSTGRES_SSLCERT",
        "sslkey": "POSTGRES_SSLKEY",
    }
    for parameter, environment_variable in environment_variables.items():
        monkeypatch.setenv(environment_variable, expected[parameter])

    assert get_database_url().query == expected
