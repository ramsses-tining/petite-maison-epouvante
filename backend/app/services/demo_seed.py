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
            "Édition reliée toile noire, 192 pages, tranche teintée et détails cuivrés. "
            "Une enquête gothique à suivre au fil de lettres retrouvées dans une maison de famille."
        ),
        "price": Decimal("19.90"),
    },
    {
        "sku": "PME-DEMO-002",
        "name": "La Nuit des corbeaux",
        "description": (
            "Roman graphique relié, 64 pages couleur. Une disparition sur les quais de la Seine, "
            "des corbeaux qui reviennent chaque nuit et des planches d'encre "
            "aux contrastes profonds."
        ),
        "price": Decimal("14.50"),
    },
    {
        "sku": "PME-DEMO-003",
        "name": "Les Archives interdites",
        "description": (
            "Recueil relié de 256 pages, fac-similés annotés et index chronologique. "
            "Reconstituez une histoire à partir de courriers, plans et pièces d'archives."
        ),
        "price": Decimal("9.90"),
    },
    {
        "sku": "PME-DEMO-004",
        "name": "L'Atlas des passages oubliés",
        "description": (
            "Atlas illustré 22 × 28 cm, 144 pages, couverture rigide et cartes dépliantes. "
            "Un parcours pièce par pièce à travers les cabinets, bibliothèques et passages oubliés."
        ),
        "price": Decimal("24.90"),
    },
    {
        "sku": "PME-DEMO-005",
        "name": "L'Herbier des heures sombres",
        "description": (
            "Carnet relié toile vert profond, 96 pages et 32 planches botaniques. "
            "Fiches d'identification, notes de terrain et conseils de conservation "
            "pour les plantes de sous-bois."
        ),
        "price": Decimal("18.50"),
    },
    {
        "sku": "PME-DEMO-006",
        "name": "Le Dernier train de minuit",
        "description": (
            "Roman broché, 320 pages. Un dernier train traverse les gares de montagne "
            "après minuit ; chaque arrêt révèle un témoin et un nouvel indice dans une "
            "enquête à suspense."
        ),
        "price": Decimal("16.90"),
    },
)

# Les descriptions historiques ne sont remplacées que si elles n'ont jamais été
# personnalisées. Les prix, noms et stocks existants restent toujours intacts.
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
    ("DEMO-PARIS", "PME-DEMO-006", 0),
    ("DEMO-LYON", "PME-DEMO-001", 3),
    ("DEMO-LYON", "PME-DEMO-002", 2),
    ("DEMO-LYON", "PME-DEMO-003", 0),
    ("DEMO-LYON", "PME-DEMO-004", 1),
    ("DEMO-LYON", "PME-DEMO-005", 4),
    ("DEMO-LYON", "PME-DEMO-006", 3),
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
        elif product.description == LEGACY_DESCRIPTIONS.get(values["sku"]):
            product.description = values["description"]
        products[values["sku"]] = product

    db.flush()

    for store_code, sku, quantity in DEMO_STOCKS:
        store = stores[store_code]
        product = products[sku]
        stock = db.get(StoreStock, {"store_id": store.id, "product_id": product.id})
        if stock is None:
            db.add(
                StoreStock(store_id=store.id, product_id=product.id, quantity=quantity)
            )
            created["stocks"] += 1

    db.flush()
    return created
