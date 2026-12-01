"""Création du moteur SQLAlchemy et gestion des sessions."""

from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_database_url

engine = create_engine(get_database_url(), pool_pre_ping=True)
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    expire_on_commit=False,
)


def get_db() -> Generator[Session, None, None]:
    """Fournir une session par requête et la fermer à la fin."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
