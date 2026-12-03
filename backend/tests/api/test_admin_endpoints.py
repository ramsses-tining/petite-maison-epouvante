"""Tests des routes d'administration du catalogue et des stocks."""

from collections.abc import Generator
from decimal import Decimal
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.session import get_db
from app.main import app
from app.models import Product, StockMovement, Store, StoreStock
from app.security.oidc import AuthenticatedUser, get_current_user

STORE_ID = UUID("30000000-0000-0000-0000-000000000001")
PRODUCT_ID = UUID("40000000-0000-0000-0000-000000000001")
OTHER_PRODUCT_ID = UUID("40000000-0000-0000-0000-000000000002")


def authenticate_as(roles: list[str] | None = None) -> None:
    """Remplacer le fournisseur OIDC par une identité déterministe."""
    user = AuthenticatedUser(
        subject="admin-subject-001",
        username="test-admin",
        roles=roles if roles is not None else ["admin"],
    )
    app.dependency_overrides[get_current_user] = lambda: user


def clear_authentication() -> None:
    """Retirer l'override OIDC pour tester l'absence de session."""
    app.dependency_overrides.pop(get_current_user, None)


def stock_environment() -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
    """Créer une base SQLite isolée avec un magasin et deux produits."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with factory() as session:
        session.add_all(
            [
                Store(
                    id=STORE_ID,
                    code="ADMIN-PARIS",
                    name="Boutique administrative",
                    city="Paris",
                ),
                Product(
                    id=PRODUCT_ID,
                    sku="PME-ADMIN-001",
                    name="Produit existant",
                    description="Produit de test.",
                    price=Decimal("12.50"),
                ),
                Product(
                    id=OTHER_PRODUCT_ID,
                    sku="PME-ADMIN-002",
                    name="Autre produit",
                    description="Deuxième produit de test.",
                    price=Decimal("8.00"),
                ),
            ]
        )
        session.flush()
        session.add_all(
            [
                StoreStock(store_id=STORE_ID, product_id=PRODUCT_ID, quantity=5),
                StoreStock(store_id=STORE_ID, product_id=OTHER_PRODUCT_ID, quantity=0),
            ]
        )
        session.commit()

    def override_get_db() -> Generator[Session, None, None]:
        with factory() as session:
            yield session

    app.dependency_overrides[get_db] = override_get_db
    clear_authentication()
    try:
        with TestClient(app) as client:
            yield client, factory
    finally:
        app.dependency_overrides.pop(get_db, None)
        clear_authentication()
        engine.dispose()


def test_admin_routes_require_admin_role(
) -> None:
    yield_fixture = stock_environment()
    client, _factory = next(yield_fixture)
    try:
        clear_authentication()
        assert client.get("/admin/products").status_code == 401

        authenticate_as(["customer"])
        assert client.get("/admin/products").status_code == 403

        authenticate_as(["admin"])
        assert client.get("/admin/products").status_code == 200
    finally:
        try:
            next(yield_fixture)
        except StopIteration:
            pass


def test_admin_can_create_update_and_deactivate_product(
) -> None:
    yield_fixture = stock_environment()
    client, factory = next(yield_fixture)
    try:
        authenticate_as()
        created = client.post(
            "/admin/products",
            json={
                "sku": "PME-ADMIN-NEW",
                "name": "Le livre des seuils",
                "description": "Un nouvel ouvrage.",
                "price": "21.90",
                "currency": "EUR",
            },
        )
        assert created.status_code == 201
        created_product = created.json()
        assert created_product["is_active"] is True
        created_id = UUID(created_product["id"])

        with factory() as session:
            stock = session.get(StoreStock, {"store_id": STORE_ID, "product_id": created_id})
            assert stock is not None
            assert stock.quantity == 0

        updated = client.put(
            f"/admin/products/{created_id}",
            json={
                "sku": "PME-ADMIN-NEW",
                "name": "Le livre des seuils - édition revue",
                "description": "Description corrigée.",
                "price": "22.00",
                "currency": "EUR",
                "is_active": False,
            },
        )
        assert updated.status_code == 200
        assert updated.json()["name"] == "Le livre des seuils - édition revue"
        assert updated.json()["is_active"] is False

        public_catalogue = client.get("/products")
        assert public_catalogue.status_code == 200
        assert all(item["id"] != str(created_id) for item in public_catalogue.json())
        admin_catalogue = client.get("/admin/products")
        assert any(item["id"] == str(created_id) for item in admin_catalogue.json())
    finally:
        try:
            next(yield_fixture)
        except StopIteration:
            pass


def test_admin_rejects_duplicate_sku(
) -> None:
    yield_fixture = stock_environment()
    client, _factory = next(yield_fixture)
    try:
        authenticate_as()
        response = client.post(
            "/admin/products",
            json={
                "sku": "PME-ADMIN-001",
                "name": "SKU déjà utilisé",
                "price": "10.00",
            },
        )
        assert response.status_code == 409
        assert response.json()["detail"] == "Ce SKU est déjà utilisé."
    finally:
        try:
            next(yield_fixture)
        except StopIteration:
            pass


def test_admin_stock_adjustment_is_atomic_and_audited(
) -> None:
    yield_fixture = stock_environment()
    client, factory = next(yield_fixture)
    try:
        authenticate_as()
        adjusted = client.post(
            f"/admin/stores/{STORE_ID}/products/{PRODUCT_ID}/adjustments",
            json={"delta": -2, "reason": "Inventaire physique"},
        )
        assert adjusted.status_code == 201
        movement = adjusted.json()
        assert movement["delta"] == -2
        assert movement["quantity_before"] == 5
        assert movement["quantity_after"] == 3
        assert movement["actor_sub"] == "admin-subject-001"

        stocks = client.get(f"/admin/stores/{STORE_ID}/stocks")
        assert stocks.status_code == 200
        product_stock = next(row for row in stocks.json() if row["product_id"] == str(PRODUCT_ID))
        assert product_stock["quantity"] == 3

        rejected = client.post(
            f"/admin/stores/{STORE_ID}/products/{PRODUCT_ID}/adjustments",
            json={"delta": -4, "reason": "Contrôle stock"},
        )
        assert rejected.status_code == 409
        assert rejected.json()["detail"] == "Cet ajustement rendrait le stock négatif."

        history = client.get(f"/admin/stores/{STORE_ID}/movements")
        assert history.status_code == 200
        assert len(history.json()) == 1
        assert history.json()[0]["id"] == movement["id"]

        with factory() as session:
            stock = session.get(StoreStock, {"store_id": STORE_ID, "product_id": PRODUCT_ID})
            movements = list(session.scalars(select(StockMovement)).all())
            assert stock is not None and stock.quantity == 3
            assert len(movements) == 1
    finally:
        try:
            next(yield_fixture)
        except StopIteration:
            pass


def test_admin_rejects_zero_adjustment_and_unknown_entities(
) -> None:
    yield_fixture = stock_environment()
    client, _factory = next(yield_fixture)
    try:
        authenticate_as()
        zero = client.post(
            f"/admin/stores/{STORE_ID}/products/{PRODUCT_ID}/adjustments",
            json={"delta": 0, "reason": "Inventaire"},
        )
        assert zero.status_code == 422

        missing_product = client.post(
            f"/admin/stores/{STORE_ID}/products/40000000-0000-0000-0000-000000000099/adjustments",
            json={"delta": 1, "reason": "Réception"},
        )
        assert missing_product.status_code == 404

        missing_store = client.get(
            "/admin/stores/30000000-0000-0000-0000-000000000099/stocks"
        )
        assert missing_store.status_code == 404
    finally:
        try:
            next(yield_fixture)
        except StopIteration:
            pass
