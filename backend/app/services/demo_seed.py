"""Création idempotente de données fictives pour les démonstrations."""

from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product
from app.models.store import Store
from app.models.store_stock import StoreStock

DEMO_STORES = (
    {"code": "DEMO-PARIS", "name": "Boutique Paris Centre", "city": "Paris"},
    {"code": "DEMO-LYON", "name": "Boutique Lyon Centre", "city": "Lyon"},
)

DEMO_PRODUCTS = (
    {
        "sku": "PME-DEMO-001",
        "name": "Le Grimoire des ombres",
        "description": "Un livre fictif pour les démonstrations du catalogue.",
        "price": Decimal("19.90"),
    },
    {
        "sku": "PME-DEMO-002",
        "name": "La Nuit des corbeaux",
        "description": "Une bande dessinée fictive pour les démonstrations.",
        "price": Decimal("14.50"),
    },
    {
        "sku": "PME-DEMO-003",
        "name": "Les Archives interdites",
        "description": "Un recueil fictif pour les démonstrations.",
        "price": Decimal("9.90"),
    },
)

DEMO_STOCKS = (
    ("DEMO-PARIS", "PME-DEMO-001", 8),
    ("DEMO-PARIS", "PME-DEMO-002", 0),
    ("DEMO-PARIS", "PME-DEMO-003", 4),
    ("DEMO-LYON", "PME-DEMO-001", 3),
    ("DEMO-LYON", "PME-DEMO-002", 2),
    ("DEMO-LYON", "PME-DEMO-003", 0),
)


def seed_demo_data(db: Session) -> dict[str, int]:
    """Créer les enregistrements manquants sans écraser les données existantes."""
    created = {"stores": 0, "products": 0, "stocks": 0}
    stores: dict[str, Store] = {}
    products: dict[str, Product] = {}

    for values in DEMO_STORES:
        store = db.scalar(select(Store).where(Store.code == values["code"]))
        if store is None:
            store = Store(**values)
            db.add(store)
            created["stores"] += 1
        stores[values["code"]] = store

    for values in DEMO_PRODUCTS:
        product = db.scalar(select(Product).where(Product.sku == values["sku"]))
        if product is None:
            product = Product(**values)
            db.add(product)
            created["products"] += 1
        products[values["sku"]] = product

    db.flush()

    for store_code, sku, quantity in DEMO_STOCKS:
        store = stores[store_code]
        product = products[sku]
        stock = db.get(StoreStock, {"store_id": store.id, "product_id": product.id})
        if stock is None:
            db.add(StoreStock(store_id=store.id, product_id=product.id, quantity=quantity))
            created["stocks"] += 1

    return created
