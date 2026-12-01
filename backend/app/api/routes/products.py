"""Routes publiques de consultation du catalogue."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.product import Product
from app.schemas.product import ProductRead
from app.services.products import get_active_product, list_active_products

router = APIRouter(prefix="/products", tags=["Catalogue"])


@router.get(
    "",
    response_model=list[ProductRead],
    summary="Consulter le catalogue",
)
def list_catalogue_products(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Product]:
    """Lister les produits actifs avec une pagination simple."""
    return list_active_products(db, limit=limit, offset=offset)


@router.get(
    "/{product_id}",
    response_model=ProductRead,
    summary="Consulter un produit",
)
def read_catalogue_product(
    product_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> Product:
    """Retourner un produit actif ou une réponse 404."""
    product = get_active_product(db, product_id)

    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produit introuvable.",
        )

    return product
