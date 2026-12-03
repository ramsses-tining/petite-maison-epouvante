"""Routes protégées de création et de consultation des commandes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.order import OrderCreate, OrderRead
from app.security.oidc import AuthenticatedUser, require_realm_roles
from app.services.orders import (
    InsufficientStockError,
    ProductNotFoundError,
    StoreNotFoundError,
    create_customer_order,
    get_customer_order,
    list_customer_orders,
)

router = APIRouter(prefix="/orders", tags=["Commandes"])


@router.post(
    "",
    response_model=OrderRead,
    status_code=status.HTTP_201_CREATED,
    summary="Créer une commande et réserver les stocks",
)
def create_order(
    order_data: OrderCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[AuthenticatedUser, Depends(require_realm_roles("customer"))],
) -> OrderRead:
    """Créer une commande pour le client identifié par le sujet OIDC."""
    try:
        return create_customer_order(
            db,
            customer_sub=current_user.subject,
            order_data=order_data,
        )
    except StoreNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Magasin introuvable ou inactif.",
        ) from exc
    except ProductNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Un produit demandé est introuvable ou inactif.",
        ) from exc
    except InsufficientStockError as exc:
        sku = str(exc)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Stock insuffisant pour le produit {sku}.",
        ) from exc


@router.get(
    "",
    response_model=list[OrderRead],
    summary="Lister les commandes du client connecté",
)
def list_orders(
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[AuthenticatedUser, Depends(require_realm_roles("customer"))],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[OrderRead]:
    """Retourner les commandes appartenant au sujet OIDC courant."""
    return list_customer_orders(
        db,
        customer_sub=current_user.subject,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{order_id}",
    response_model=OrderRead,
    summary="Consulter une commande du client connecté",
)
def read_order(
    order_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[AuthenticatedUser, Depends(require_realm_roles("customer"))],
) -> OrderRead:
    """Retourner une commande uniquement à son propriétaire."""
    order = get_customer_order(
        db,
        customer_sub=current_user.subject,
        order_id=order_id,
    )
    if order is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Commande introuvable.",
        )
    return order
