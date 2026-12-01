"""Routes publiques de consultation des magasins et des stocks."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.store import Store
from app.schemas.store import StoreAvailabilityRead, StoreRead
from app.services.stores import (
    get_active_product,
    get_active_store,
    get_stock_quantity,
    list_active_stores,
)

router = APIRouter(prefix="/stores", tags=["Magasins et stocks"])


@router.get(
    "",
    response_model=list[StoreRead],
    summary="Consulter les magasins",
)
def list_stores(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Store]:
    """Lister les magasins actifs avec une pagination simple."""
    return list_active_stores(db, limit=limit, offset=offset)


@router.get(
    "/{store_id}/products/{product_id}/availability",
    response_model=StoreAvailabilityRead,
    summary="Consulter la disponibilité d'un produit dans un magasin",
)
def read_product_availability(
    store_id: UUID,
    product_id: UUID,
    db: Annotated[Session, Depends(get_db)],
) -> StoreAvailabilityRead:
    """Retourner la quantité enregistrée pour un produit et un magasin."""
    store = get_active_store(db, store_id)
    if store is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Magasin introuvable.",
        )

    product = get_active_product(db, product_id)
    if product is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Produit introuvable.",
        )

    quantity = get_stock_quantity(db, store.id, product.id)
    return StoreAvailabilityRead(
        store_id=store.id,
        store_code=store.code,
        store_name=store.name,
        product_id=product.id,
        sku=product.sku,
        product_name=product.name,
        quantity=quantity,
        available=quantity > 0,
    )
