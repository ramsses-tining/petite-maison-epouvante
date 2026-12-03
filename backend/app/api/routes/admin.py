"""Routes protégées d'administration du catalogue et des stocks."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.models.product import Product
from app.models.stock_movement import StockMovement
from app.models.store import Store
from app.models.store_stock import StoreStock
from app.schemas.admin import (
    AdminProductCreate,
    AdminProductUpdate,
    AdminStockRead,
    StockAdjustmentCreate,
    StockMovementRead,
)
from app.schemas.product import ProductRead
from app.security.oidc import AuthenticatedUser, require_realm_roles

router = APIRouter(
    prefix="/admin",
    tags=["Administration"],
    dependencies=[Depends(require_realm_roles("admin"))],
)


@router.get(
    "/products",
    response_model=list[ProductRead],
    summary="Lister tous les produits, y compris les produits inactifs",
)
def list_admin_products(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[Product]:
    """Lister le catalogue complet pour l'administration."""
    statement = (
        select(Product)
        .order_by(Product.name.asc(), Product.sku.asc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


@router.post(
    "/products",
    response_model=ProductRead,
    status_code=status.HTTP_201_CREATED,
    summary="Créer un produit et initialiser son stock à zéro",
)
def create_admin_product(
    payload: AdminProductCreate,
    db: Annotated[Session, Depends(get_db)],
) -> Product:
    """Créer un produit et sa ligne de stock pour chaque magasin existant."""
    try:
        with db.begin():
            duplicate = db.scalar(select(Product.id).where(Product.sku == payload.sku))
            if duplicate is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Ce SKU est déjà utilisé.",
                )

            product = Product(
                sku=payload.sku,
                name=payload.name,
                description=payload.description,
                price=payload.price,
                currency=payload.currency,
            )
            db.add(product)
            db.flush()

            stores = db.scalars(select(Store).order_by(Store.id)).all()
            db.add_all(
                [
                    StoreStock(store_id=store.id, product_id=product.id, quantity=0)
                    for store in stores
                ]
            )
            db.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ce SKU est déjà utilisé.",
        ) from exc

    return product


@router.put(
    "/products/{product_id}",
    response_model=ProductRead,
    summary="Modifier ou activer/désactiver un produit",
)
def update_admin_product(
    product_id: UUID,
    payload: AdminProductUpdate,
    db: Annotated[Session, Depends(get_db)],
) -> Product:
    """Mettre à jour un produit sans supprimer son historique de commandes."""
    try:
        with db.begin():
            product = db.get(Product, product_id)
            if product is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Produit introuvable.",
                )

            duplicate = db.scalar(
                select(Product.id).where(
                    Product.sku == payload.sku,
                    Product.id != product_id,
                )
            )
            if duplicate is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Ce SKU est déjà utilisé.",
                )

            product.sku = payload.sku
            product.name = payload.name
            product.description = payload.description
            product.price = payload.price
            product.currency = payload.currency
            product.is_active = payload.is_active
            db.flush()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Ce SKU est déjà utilisé.",
        ) from exc

    return product


@router.get(
    "/stores/{store_id}/stocks",
    response_model=list[AdminStockRead],
    summary="Consulter le stock complet d'un magasin",
)
def list_admin_store_stocks(
    store_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AdminStockRead]:
    """Lister les quantités, y compris pour les produits inactifs."""
    if db.get(Store, store_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Magasin introuvable.",
        )

    statement = (
        select(StoreStock, Product)
        .join(Product, Product.id == StoreStock.product_id)
        .where(StoreStock.store_id == store_id)
        .order_by(Product.name.asc(), Product.sku.asc())
        .offset(offset)
        .limit(limit)
    )
    rows = db.execute(statement).all()
    return [
        AdminStockRead(
            store_id=stock.store_id,
            product_id=product.id,
            sku=product.sku,
            product_name=product.name,
            is_active=product.is_active,
            quantity=stock.quantity,
            updated_at=stock.updated_at,
        )
        for stock, product in rows
    ]


@router.post(
    "/stores/{store_id}/products/{product_id}/adjustments",
    response_model=StockMovementRead,
    status_code=status.HTTP_201_CREATED,
    summary="Ajuster le stock et enregistrer le mouvement",
)
def adjust_admin_stock(
    store_id: UUID,
    product_id: UUID,
    payload: StockAdjustmentCreate,
    db: Annotated[Session, Depends(get_db)],
    current_user: Annotated[AuthenticatedUser, Depends(require_realm_roles("admin"))],
) -> StockMovement:
    """Ajuster atomiquement une quantité et inscrire l'acteur dans le journal."""
    with db.begin():
        if db.get(Store, store_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Magasin introuvable.",
            )
        if db.get(Product, product_id) is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Produit introuvable.",
            )

        stock = db.scalar(
            select(StoreStock)
            .where(
                StoreStock.store_id == store_id,
                StoreStock.product_id == product_id,
            )
            .with_for_update()
        )
        if stock is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="La ligne de stock n'est pas initialisée pour ce magasin.",
            )

        quantity_before = stock.quantity
        quantity_after = quantity_before + payload.delta
        if quantity_after < 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Cet ajustement rendrait le stock négatif.",
            )

        # La condition sur l'ancienne quantité protège aussi contre une mise à jour concurrente.
        result = db.execute(
            update(StoreStock)
            .where(
                StoreStock.store_id == store_id,
                StoreStock.product_id == product_id,
                StoreStock.quantity == quantity_before,
            )
            .values(quantity=quantity_after, updated_at=func.now())
        )
        if result.rowcount != 1:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Le stock a changé pendant l'ajustement. Recharge puis réessaie.",
            )

        movement = StockMovement(
            store_id=store_id,
            product_id=product_id,
            delta=payload.delta,
            quantity_before=quantity_before,
            quantity_after=quantity_after,
            reason=payload.reason,
            actor_sub=current_user.subject,
        )
        db.add(movement)
        db.flush()

    return movement


@router.get(
    "/stores/{store_id}/movements",
    response_model=list[StockMovementRead],
    summary="Consulter l'historique des mouvements de stock",
)
def list_admin_stock_movements(
    store_id: UUID,
    db: Annotated[Session, Depends(get_db)],
    product_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[StockMovement]:
    """Lire le journal d'audit d'un magasin, éventuellement filtré par produit."""
    if db.get(Store, store_id) is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Magasin introuvable.",
        )

    statement = select(StockMovement).where(StockMovement.store_id == store_id)
    if product_id is not None:
        statement = statement.where(StockMovement.product_id == product_id)
    statement = (
        statement.order_by(StockMovement.created_at.desc(), StockMovement.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())
