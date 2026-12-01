"""Accès en lecture aux produits du catalogue."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.product import Product


def list_active_products(db: Session, *, limit: int, offset: int) -> list[Product]:
    """Lister les produits actifs dans un ordre stable."""
    statement = (
        select(Product)
        .where(Product.is_active.is_(True))
        .order_by(Product.name.asc(), Product.sku.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def get_active_product(db: Session, product_id: UUID) -> Product | None:
    """Rechercher un produit actif par son identifiant."""
    statement = select(Product).where(
        Product.id == product_id,
        Product.is_active.is_(True),
    )
    return db.scalar(statement)
