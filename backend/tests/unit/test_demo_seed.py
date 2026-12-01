"""Tests du jeu de données de démonstration."""

from decimal import Decimal

from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.product import Product
from app.models.store import Store
from app.models.store_stock import StoreStock
from app.services.demo_seed import seed_demo_data


def make_test_engine():
    """Créer une base SQLite en mémoire partagée entre les connexions."""
    return create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )


def test_seed_demo_data_creates_products_stores_and_stock() -> None:
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            created = seed_demo_data(session)
            session.commit()
            assert created == {"stores": 2, "products": 3, "stocks": 6}
            assert session.scalar(select(func.count()).select_from(Store)) == 2
            assert session.scalar(select(func.count()).select_from(Product)) == 3
            assert session.scalar(select(func.count()).select_from(StoreStock)) == 6

            paris = session.scalar(select(Store).where(Store.code == "DEMO-PARIS"))
            grimoire = session.scalar(select(Product).where(Product.sku == "PME-DEMO-001"))
            assert paris is not None
            assert grimoire is not None
            available_stock = session.get(
                StoreStock, {"store_id": paris.id, "product_id": grimoire.id}
            )
            assert available_stock is not None
            assert available_stock.quantity == 8

            sold_out = session.scalar(select(Product).where(Product.sku == "PME-DEMO-002"))
            assert sold_out is not None
            sold_out_stock = session.get(
                StoreStock, {"store_id": paris.id, "product_id": sold_out.id}
            )
            assert sold_out_stock is not None
            assert sold_out_stock.quantity == 0
    finally:
        engine.dispose()


def test_seed_demo_data_is_idempotent_and_preserves_existing_stock() -> None:
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            seed_demo_data(session)
            session.commit()
            paris = session.scalar(select(Store).where(Store.code == "DEMO-PARIS"))
            grimoire = session.scalar(select(Product).where(Product.sku == "PME-DEMO-001"))
            assert paris is not None
            assert grimoire is not None
            stock = session.get(
                StoreStock, {"store_id": paris.id, "product_id": grimoire.id}
            )
            assert stock is not None
            stock.quantity = 42
            session.commit()

            second_run = seed_demo_data(session)
            session.commit()
            assert second_run == {"stores": 0, "products": 0, "stocks": 0}
            assert session.scalar(select(func.count()).select_from(Store)) == 2
            assert session.scalar(select(func.count()).select_from(Product)) == 3
            assert session.scalar(select(func.count()).select_from(StoreStock)) == 6
            persisted_stock = session.get(
                StoreStock, {"store_id": paris.id, "product_id": grimoire.id}
            )
            assert persisted_stock is not None
            assert persisted_stock.quantity == 42
            assert grimoire.price == Decimal("19.90")
    finally:
        engine.dispose()
