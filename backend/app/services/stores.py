"""Accès en lecture aux magasins et aux stocks."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product
from app.models.store import Store
from app.models.store_stock import StoreStock


def list_active_stores(db: Session, *, limit: int, offset: int) -> list[Store]:
    """Lister les magasins actifs dans un ordre stable."""
    statement = (
        select(Store)
        .where(Store.is_active.is_(True))
        .order_by(Store.name.asc(), Store.code.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def get_active_store(db: Session, store_id: UUID) -> Store | None:
    """Rechercher un magasin actif par son identifiant."""
    statement = select(Store).where(
        Store.id == store_id,
        Store.is_active.is_(True),
    )
    return db.scalar(statement)


def get_active_product(db: Session, product_id: UUID) -> Product | None:
    """Rechercher un produit actif par son identifiant."""
    statement = select(Product).where(
        Product.id == product_id,
        Product.is_active.is_(True),
    )
    return db.scalar(statement)


def get_stock_quantity(db: Session, store_id: UUID, product_id: UUID) -> int:
    """Retourner la quantité enregistrée, ou zéro si le stock est absent."""
    stock = db.get(StoreStock, {"store_id": store_id, "product_id": product_id})
    return stock.quantity if stock is not None else 0
