"""Tests HTTP des magasins et de la disponibilité des produits."""

from collections.abc import Generator
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models.product import Product
from app.models.store import Store
from app.models.store_stock import StoreStock

NANTERRE_STORE_ID = UUID("10000000-0000-0000-0000-000000000001")
PARIS_STORE_ID = UUID("10000000-0000-0000-0000-000000000002")
INACTIVE_STORE_ID = UUID("10000000-0000-0000-0000-000000000003")
ACTIVE_PRODUCT_ID = UUID("20000000-0000-0000-0000-000000000001")
ZERO_STOCK_PRODUCT_ID = UUID("20000000-0000-0000-0000-000000000002")
MISSING_STOCK_PRODUCT_ID = UUID("20000000-0000-0000-0000-000000000003")
INACTIVE_PRODUCT_ID = UUID("20000000-0000-0000-0000-000000000004")


@pytest.fixture
def stores_client() -> Generator[TestClient, None, None]:
    """Fournir une API reliée à une base SQLite isolée et préremplie."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session_factory = sessionmaker(bind=engine, autoflush=False)

    with test_session_factory() as session:
        session.add_all(
            [
                Store(
                    id=NANTERRE_STORE_ID,
                    code="NANTERRE-01",
                    name="Boutique Nanterre",
                    city="Nanterre",
                ),
                Store(
                    id=PARIS_STORE_ID,
                    code="PARIS-01",
                    name="Boutique Paris Centre",
                    city="Paris",
                ),
                Store(
                    id=INACTIVE_STORE_ID,
                    code="LYON-99",
                    name="Boutique fermée",
                    city="Lyon",
                    is_active=False,
                ),
                Product(
                    id=ACTIVE_PRODUCT_ID,
                    sku="PME-TEST-001",
                    name="Produit disponible",
                    description="Produit de démonstration.",
                    price=Decimal("10.00"),
                ),
                Product(
                    id=ZERO_STOCK_PRODUCT_ID,
                    sku="PME-TEST-002",
                    name="Produit épuisé",
                    description="Produit de démonstration.",
                    price=Decimal("12.00"),
                ),
                Product(
                    id=MISSING_STOCK_PRODUCT_ID,
                    sku="PME-TEST-003",
                    name="Produit sans ligne de stock",
                    description="Produit de démonstration.",
                    price=Decimal("15.00"),
                ),
                Product(
                    id=INACTIVE_PRODUCT_ID,
                    sku="PME-TEST-004",
                    name="Produit inactif",
                    description="Produit non exposé.",
                    price=Decimal("5.00"),
                    is_active=False,
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                StoreStock(
                    store_id=NANTERRE_STORE_ID,
                    product_id=ACTIVE_PRODUCT_ID,
                    quantity=3,
                ),
                StoreStock(
                    store_id=PARIS_STORE_ID,
                    product_id=ZERO_STOCK_PRODUCT_ID,
                    quantity=0,
                ),
            ]
        )
        session.commit()

    def override_get_db() -> Generator[Session, None, None]:
        with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        with TestClient(app) as client:
            yield client
    finally:
        app.dependency_overrides.pop(get_db, None)
        engine.dispose()


def test_stores_returns_only_active_stores_in_stable_order(
    stores_client: TestClient,
) -> None:
    response = stores_client.get("/stores")

    assert response.status_code == 200
    assert [store["name"] for store in response.json()] == [
        "Boutique Nanterre",
        "Boutique Paris Centre",
    ]


def test_stores_supports_pagination(stores_client: TestClient) -> None:
    response = stores_client.get("/stores", params={"limit": 1, "offset": 1})

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["code"] == "PARIS-01"


def test_availability_reports_positive_stock(stores_client: TestClient) -> None:
    response = stores_client.get(
        f"/stores/{NANTERRE_STORE_ID}/products/{ACTIVE_PRODUCT_ID}/availability"
    )

    assert response.status_code == 200
    assert response.json()["quantity"] == 3
    assert response.json()["available"] is True
    assert response.json()["store_code"] == "NANTERRE-01"


def test_availability_reports_zero_stock(stores_client: TestClient) -> None:
    response = stores_client.get(
        f"/stores/{PARIS_STORE_ID}/products/{ZERO_STOCK_PRODUCT_ID}/availability"
    )

    assert response.status_code == 200
    assert response.json()["quantity"] == 0
    assert response.json()["available"] is False


def test_availability_treats_missing_stock_as_zero(stores_client: TestClient) -> None:
    response = stores_client.get(
        f"/stores/{NANTERRE_STORE_ID}/products/{MISSING_STOCK_PRODUCT_ID}/availability"
    )

    assert response.status_code == 200
    assert response.json()["quantity"] == 0
    assert response.json()["available"] is False


@pytest.mark.parametrize(
    "store_id",
    [
        INACTIVE_STORE_ID,
        UUID("10000000-0000-0000-0000-000000000099"),
    ],
)
def test_availability_rejects_inactive_or_unknown_stores(
    stores_client: TestClient,
    store_id: UUID,
) -> None:
    response = stores_client.get(
        f"/stores/{store_id}/products/{ACTIVE_PRODUCT_ID}/availability"
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Magasin introuvable."}


@pytest.mark.parametrize(
    "product_id",
    [
        INACTIVE_PRODUCT_ID,
        UUID("20000000-0000-0000-0000-000000000099"),
    ],
)
def test_availability_rejects_inactive_or_unknown_products(
    stores_client: TestClient,
    product_id: UUID,
) -> None:
    response = stores_client.get(
        f"/stores/{NANTERRE_STORE_ID}/products/{product_id}/availability"
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Produit introuvable."}
