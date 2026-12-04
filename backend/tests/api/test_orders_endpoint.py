"""Tests HTTP des commandes, du stock et de l'isolation client."""

from collections.abc import Generator
from decimal import Decimal
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Order, OutboxEvent, Product, Store, StoreStock
from app.security.oidc import AuthenticatedUser, get_current_user

STORE_ID = UUID("10000000-0000-0000-0000-000000000001")
PRODUCT_A_ID = UUID("20000000-0000-0000-0000-000000000001")
PRODUCT_B_ID = UUID("20000000-0000-0000-0000-000000000002")


@pytest.fixture
def order_environment() -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
    """Fournir une API et une base SQLite isolées pour les tests de commandes."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        expire_on_commit=False,
    )

    with test_session_factory() as session:
        session.add_all(
            [
                Store(
                    id=STORE_ID,
                    code="TEST-PARIS",
                    name="Boutique de test",
                    city="Paris",
                ),
                Product(
                    id=PRODUCT_A_ID,
                    sku="PME-ORDER-001",
                    name="Le premier ouvrage",
                    description="Produit de test.",
                    price=Decimal("10.00"),
                ),
                Product(
                    id=PRODUCT_B_ID,
                    sku="PME-ORDER-002",
                    name="Le second ouvrage",
                    description="Produit de test.",
                    price=Decimal("5.50"),
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                StoreStock(store_id=STORE_ID, product_id=PRODUCT_A_ID, quantity=5),
                StoreStock(store_id=STORE_ID, product_id=PRODUCT_B_ID, quantity=1),
            ]
        )
        session.commit()

    def override_get_db() -> Generator[Session, None, None]:
        with test_session_factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides.pop(get_current_user, None)
    try:
        with TestClient(app) as client:
            yield client, test_session_factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(get_current_user, None)
        engine.dispose()


def authenticate_as(subject: str, roles: list[str] | None = None) -> None:
    """Remplacer Keycloak par une identité déterministe pour un test API isolé."""
    user = AuthenticatedUser(
        subject=subject,
        username=f"user-{subject}",
        roles=roles if roles is not None else ["customer"],
    )
    app.dependency_overrides[get_current_user] = lambda: user


def build_payload(
    *,
    items: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Construire une demande de commande de démonstration."""
    return {
        "store_id": str(STORE_ID),
        "items": items if items is not None else [{"product_id": str(PRODUCT_A_ID), "quantity": 2}],
    }


def stock_quantity(
    session_factory: sessionmaker[Session],
    product_id: UUID,
) -> int:
    """Lire la quantité enregistrée pour un produit du magasin de test."""
    with session_factory() as session:
        stock = session.get(StoreStock, {"store_id": STORE_ID, "product_id": product_id})
        return stock.quantity if stock is not None else 0


def order_count(session_factory: sessionmaker[Session]) -> int:
    """Compter les commandes persistées dans la base de test."""
    with session_factory() as session:
        return session.scalar(select(func.count()).select_from(Order)) or 0


def test_create_order_reserves_stock_and_uses_server_prices(
    order_environment: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, session_factory = order_environment
    authenticate_as("customer-123")

    response = client.post(
        "/orders",
        json={
            **build_payload(),
            "items": [
                {
                    "product_id": str(PRODUCT_A_ID),
                    "quantity": 2,
                    "unit_price": "0.01",
                }
            ],
        },
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["status"] == "PENDING_PAYMENT"
    assert payload["total_amount"] == "20.00"
    assert payload["currency"] == "EUR"
    assert payload["items"] == [
        {
            "id": payload["items"][0]["id"],
            "product_id": str(PRODUCT_A_ID),
            "product_sku": "PME-ORDER-001",
            "product_name": "Le premier ouvrage",
            "unit_price": "10.00",
            "quantity": 2,
            "line_total": "20.00",
        }
    ]
    assert stock_quantity(session_factory, PRODUCT_A_ID) == 3
    assert order_count(session_factory) == 1
    with session_factory() as session:
        events = list(session.scalars(select(OutboxEvent)).all())

    assert len(events) == 1
    event = events[0]
    assert event.event_type == "order.created"
    assert event.schema_version == 1
    assert event.aggregate_type == "order"
    assert event.aggregate_id == UUID(payload["id"])
    assert event.payload == {
        "order_id": payload["id"],
        "store_id": str(STORE_ID),
        "status": "PENDING_PAYMENT",
        "total_amount": "20.00",
        "currency": "EUR",
        "item_count": 1,
    }
    assert "customer_sub" not in event.payload


def test_insufficient_stock_rolls_back_every_item_and_the_order(
    order_environment: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, session_factory = order_environment
    authenticate_as("customer-123")

    response = client.post(
        "/orders",
        json=build_payload(
            items=[
                {"product_id": str(PRODUCT_A_ID), "quantity": 2},
                {"product_id": str(PRODUCT_B_ID), "quantity": 2},
            ]
        ),
    )

    assert response.status_code == 409
    assert "PME-ORDER-002" in response.json()["detail"]
    assert stock_quantity(session_factory, PRODUCT_A_ID) == 5
    assert stock_quantity(session_factory, PRODUCT_B_ID) == 1
    assert order_count(session_factory) == 0
    with session_factory() as session:
        assert session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


def test_order_validation_rejects_duplicate_products(
    order_environment: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _session_factory = order_environment
    authenticate_as("customer-123")

    response = client.post(
        "/orders",
        json=build_payload(
            items=[
                {"product_id": str(PRODUCT_A_ID), "quantity": 1},
                {"product_id": str(PRODUCT_A_ID), "quantity": 1},
            ]
        ),
    )

    assert response.status_code == 422


def test_orders_require_an_authenticated_customer(
    order_environment: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _session_factory = order_environment

    anonymous_response = client.get("/orders")
    assert anonymous_response.status_code == 401

    authenticate_as("manager-123", roles=["store_manager"])
    forbidden_response = client.get("/orders")
    assert forbidden_response.status_code == 403


def test_customer_order_history_is_private(
    order_environment: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _session_factory = order_environment
    authenticate_as("customer-123")
    create_response = client.post("/orders", json=build_payload())
    assert create_response.status_code == 201
    order_id = create_response.json()["id"]

    own_history = client.get("/orders")
    assert own_history.status_code == 200
    assert [item["id"] for item in own_history.json()] == [order_id]

    authenticate_as("customer-456")
    foreign_history = client.get("/orders")
    assert foreign_history.status_code == 200
    assert foreign_history.json() == []

    foreign_detail = client.get(f"/orders/{order_id}")
    assert foreign_detail.status_code == 404

    authenticate_as("customer-123")
    own_detail = client.get(f"/orders/{order_id}")
    assert own_detail.status_code == 200
    assert own_detail.json()["id"] == order_id


def test_order_rejects_unknown_store_and_product(
    order_environment: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, _session_factory = order_environment
    authenticate_as("customer-123")

    unknown_store = client.post(
        "/orders",
        json={
            "store_id": "10000000-0000-0000-0000-000000000099",
            "items": [{"product_id": str(PRODUCT_A_ID), "quantity": 1}],
        },
    )
    assert unknown_store.status_code == 404

    unknown_product = client.post(
        "/orders",
        json=build_payload(
            items=[
                {
                    "product_id": "20000000-0000-0000-0000-000000000099",
                    "quantity": 1,
                }
            ]
        ),
    )
    assert unknown_product.status_code == 404
    assert order_count(_session_factory) == 0
