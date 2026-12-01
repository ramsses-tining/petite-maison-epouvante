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
