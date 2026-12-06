"""Tests du seed idempotent du catalogue et des stocks."""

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


def test_seed_demo_data_creates_six_products_two_stores_and_stock() -> None:
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            created = seed_demo_data(session)
            session.commit()
            assert created == {"stores": 2, "products": 6, "stocks": 12}
            assert session.scalar(select(func.count()).select_from(Store)) == 2
            assert session.scalar(select(func.count()).select_from(Product)) == 6
            assert session.scalar(select(func.count()).select_from(StoreStock)) == 12

            paris = session.scalar(select(Store).where(Store.code == "DEMO-PARIS"))
            grimoire = session.scalar(select(Product).where(Product.sku == "PME-DEMO-001"))
            assert paris is not None
            assert grimoire is not None
            stock = session.get(StoreStock, {"store_id": paris.id, "product_id": grimoire.id})
            assert stock is not None
            assert stock.quantity == 8
            assert "fictif" not in grimoire.description.lower()

            sold_out = session.scalar(select(Product).where(Product.sku == "PME-DEMO-002"))
            assert sold_out is not None
            sold_out_stock = session.get(
                StoreStock, {"store_id": paris.id, "product_id": sold_out.id}
            )
            assert sold_out_stock is not None
            assert sold_out_stock.quantity == 0
    finally:
        engine.dispose()


def test_seed_demo_data_is_idempotent_and_preserves_existing_stock_and_edits() -> None:
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            seed_demo_data(session)
            session.commit()
            paris = session.scalar(select(Store).where(Store.code == "DEMO-PARIS"))
            grimoire = session.scalar(select(Product).where(Product.sku == "PME-DEMO-001"))
            corbeaux = session.scalar(select(Product).where(Product.sku == "PME-DEMO-002"))
            assert paris is not None
            assert grimoire is not None
            assert corbeaux is not None
            stock = session.get(StoreStock, {"store_id": paris.id, "product_id": grimoire.id})
            assert stock is not None
            stock.quantity = 42
            corbeaux.description = "Description personnalisée par le responsable du catalogue."
            session.commit()

            second_run = seed_demo_data(session)
            session.commit()
            assert second_run == {"stores": 0, "products": 0, "stocks": 0}
            assert session.scalar(select(func.count()).select_from(Store)) == 2
            assert session.scalar(select(func.count()).select_from(Product)) == 6
            assert session.scalar(select(func.count()).select_from(StoreStock)) == 12
            persisted_stock = session.get(
                StoreStock, {"store_id": paris.id, "product_id": grimoire.id}
            )
            assert persisted_stock is not None
            assert persisted_stock.quantity == 42
            assert grimoire.price == Decimal("19.90")
            assert corbeaux.description == (
                "Description personnalisée par le responsable du catalogue."
            )
    finally:
        engine.dispose()


def test_seed_demo_data_only_replaces_known_legacy_descriptions() -> None:
    engine = make_test_engine()
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as session:
            seed_demo_data(session)
            session.commit()
            grimoire = session.scalar(select(Product).where(Product.sku == "PME-DEMO-001"))
            corbeaux = session.scalar(select(Product).where(Product.sku == "PME-DEMO-002"))
            assert grimoire is not None
            assert corbeaux is not None
            grimoire.description = "Un livre fictif pour les démonstrations du catalogue."
            corbeaux.description = "Texte éditorial rédigé par l'équipe."
            session.commit()

            seed_demo_data(session)
            session.commit()

            assert "Relié toile noire" in grimoire.description
            assert corbeaux.description == "Texte éditorial rédigé par l'équipe."
    finally:
        engine.dispose()
