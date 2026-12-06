"""Création idempotente du catalogue et des stocks de référence."""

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
        "description": (
            "Relié toile noire, dorure à chaud et tranche teintée. Trois récits "
            "nocturnes annotés à l'encre sépia, accompagnés d'un index des symboles."
        ),
        "price": Decimal("19.90"),
    },
    {
        "sku": "PME-DEMO-002",
        "name": "La Nuit des corbeaux",
        "description": (
            "Roman graphique en noir et cuivre : une archiviste suit le vol des "
            "corbeaux jusqu'à un village où les cloches sonnent sans église. "
            "Album cartonné de 96 pages."
        ),
        "price": Decimal("14.50"),
    },
    {
        "sku": "PME-DEMO-003",
        "name": "Les Archives interdites",
        "description": (
            "Dossier illustré de vingt-quatre planches, fac-similés et notes de "
            "conservation autour d'objets retrouvés dans une maison murée. "
            "Format relié sur papier ivoire."
        ),
        "price": Decimal("9.90"),
    },
    {
        "sku": "PME-DEMO-004",
        "name": "Le Cabinet des heures perdues",
        "description": (
            "Atlas grand format de douze cartes anciennes annotées, avec index "
            "des passages oubliés et repères pour relier chaque lieu à son récit. "
            "Couverture toile et marquage cuivre."
        ),
        "price": Decimal("24.90"),
    },
    {
        "sku": "PME-DEMO-005",
        "name": "L'Herbier des lieux oubliés",
        "description": (
            "Carnet botanique relié, 48 planches de plantes des sous-bois, croquis "
            "à l'encre et fiches de cueillette. Papier ivoire adapté aux annotations."
        ),
        "price": Decimal("16.90"),
    },
    {
        "sku": "PME-DEMO-006",
        "name": "La Clef du dernier étage",
        "description": (
            "Roman court de 180 pages autour d'une serrure qui n'apparaît qu'à la "
            "dernière heure du jour. Édition cousue, tranche rouge sombre et "
            "frontispice gravé."
        ),
        "price": Decimal("12.90"),
    },
)

# Ces formulations sont les seules anciennes descriptions que le seed
# peut remplacer. Toute description modifiée par l'administration est préservée.
LEGACY_DESCRIPTIONS = {
    "PME-DEMO-001": "Un livre fictif pour les démonstrations du catalogue.",
    "PME-DEMO-002": "Une bande dessinée fictive pour les démonstrations.",
    "PME-DEMO-003": "Un recueil fictif pour les démonstrations.",
}

DEMO_STOCKS = (
    ("DEMO-PARIS", "PME-DEMO-001", 8),
    ("DEMO-PARIS", "PME-DEMO-002", 0),
    ("DEMO-PARIS", "PME-DEMO-003", 4),
    ("DEMO-PARIS", "PME-DEMO-004", 5),
    ("DEMO-PARIS", "PME-DEMO-005", 2),
    ("DEMO-PARIS", "PME-DEMO-006", 1),
    ("DEMO-LYON", "PME-DEMO-001", 3),
    ("DEMO-LYON", "PME-DEMO-002", 2),
    ("DEMO-LYON", "PME-DEMO-003", 0),
    ("DEMO-LYON", "PME-DEMO-004", 1),
    ("DEMO-LYON", "PME-DEMO-005", 6),
    ("DEMO-LYON", "PME-DEMO-006", 0),
)


def seed_demo_data(db: Session) -> dict[str, int]:
    """Créer les enregistrements manquants sans écraser les données gérées."""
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
        elif (
            values["sku"] in LEGACY_DESCRIPTIONS
            and product.description == LEGACY_DESCRIPTIONS[values["sku"]]
        ):
            product.description = values["description"]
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
