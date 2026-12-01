"""Tests des contraintes du modèle de stock par magasin."""

from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.product import Product
from app.models.store import Store
from app.models.store_stock import StoreStock


def test_store_stock_rejects_negative_quantity() -> None:
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)

    try:
        with Session(engine) as session:
            store = Store(code="TEST-01", name="Boutique test", city="Paris")
            product = Product(
                sku="PME-NEG-001",
                name="Produit test",
                price=Decimal("5.00"),
            )
            session.add_all([store, product])
            session.flush()

            session.add(
                StoreStock(
                    store_id=store.id,
                    product_id=product.id,
                    quantity=-1,
                )
            )
            with pytest.raises(IntegrityError):
                session.commit()
    finally:
        engine.dispose()
