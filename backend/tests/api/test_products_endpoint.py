"""Tests HTTP du catalogue de produits."""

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

ACTIVE_PRODUCT_ID = UUID("00000000-0000-0000-0000-000000000001")
SECOND_PRODUCT_ID = UUID("00000000-0000-0000-0000-000000000002")
INACTIVE_PRODUCT_ID = UUID("00000000-0000-0000-0000-000000000003")


@pytest.fixture
def catalogue_client() -> Generator[TestClient, None, None]:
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
                Product(
                    id=ACTIVE_PRODUCT_ID,
                    sku="PME-ZOMBIE-001",
                    name="Zombie de papier",
                    description="Un livre de démonstration.",
                    price=Decimal("9.90"),
                ),
                Product(
                    id=SECOND_PRODUCT_ID,
                    sku="PME-ABIME-001",
                    name="Les Abîmes",
                    description="Une bande dessinée de démonstration.",
                    price=Decimal("14.50"),
                ),
                Product(
                    id=INACTIVE_PRODUCT_ID,
                    sku="PME-SECRET-001",
                    name="Produit masqué",
                    description="Ce produit ne doit pas apparaître.",
                    price=Decimal("4.00"),
                    is_active=False,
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


def test_catalogue_returns_only_active_products_in_stable_order(
    catalogue_client: TestClient,
) -> None:
    response = catalogue_client.get("/products")

    assert response.status_code == 200
    payload = response.json()
    assert [product["name"] for product in payload] == [
        "Les Abîmes",
        "Zombie de papier",
    ]
    assert all(product["is_active"] for product in payload)
    assert payload[0]["price"] == "14.50"


def test_catalogue_supports_limit_and_offset(catalogue_client: TestClient) -> None:
    response = catalogue_client.get("/products", params={"limit": 1, "offset": 1})

    assert response.status_code == 200
    payload = response.json()
    assert len(payload) == 1
    assert payload[0]["name"] == "Zombie de papier"


def test_catalogue_rejects_invalid_pagination(catalogue_client: TestClient) -> None:
    response = catalogue_client.get("/products", params={"limit": 0})

    assert response.status_code == 422


def test_product_detail_returns_an_active_product(catalogue_client: TestClient) -> None:
    response = catalogue_client.get(f"/products/{ACTIVE_PRODUCT_ID}")

    assert response.status_code == 200
    assert response.json()["id"] == str(ACTIVE_PRODUCT_ID)
    assert response.json()["sku"] == "PME-ZOMBIE-001"


@pytest.mark.parametrize(
    "product_id",
    [
        INACTIVE_PRODUCT_ID,
        UUID("00000000-0000-0000-0000-000000000099"),
    ],
)
def test_product_detail_hides_inactive_and_unknown_products(
    catalogue_client: TestClient,
    product_id: UUID,
) -> None:
    response = catalogue_client.get(f"/products/{product_id}")

    assert response.status_code == 404
    assert response.json() == {"detail": "Produit introuvable."}
