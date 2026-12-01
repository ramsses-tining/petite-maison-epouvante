"""Tests du modèle produit avec une base SQLite isolée."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models import Product


def make_test_engine():
    """Créer une base SQLite en mémoire partagée entre les connexions."""
    return create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


def test_product_can_be_saved_and_reloaded() -> None:
    engine = make_test_engine()
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as session:
            product = Product(
                sku="PME-BOOK-001",
                name="Livre de démonstration",
                description="Premier produit de test.",
                price=Decimal("14.90"),
            )
            session.add(product)
            session.commit()

            saved_product = session.scalar(
                select(Product).where(Product.sku == "PME-BOOK-001")
            )

            assert saved_product is not None
            assert saved_product.name == "Livre de démonstration"
            assert saved_product.price == Decimal("14.90")
            assert saved_product.currency == "EUR"
            assert saved_product.is_active is True
            assert saved_product.id is not None
            assert saved_product.created_at is not None
    finally:
        engine.dispose()


def test_product_rejects_negative_price() -> None:
    engine = make_test_engine()
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as session:
            session.add(
                Product(
                    sku="PME-INVALID-001",
                    name="Produit invalide",
                    price=Decimal("-1.00"),
                )
            )
            with pytest.raises(IntegrityError):
                session.commit()
    finally:
        engine.dispose()
