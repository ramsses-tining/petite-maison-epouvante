"""Règles métier de création et de consultation des commandes."""

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, selectinload

from app.models.order import Order, OrderItem
from app.models.outbox_event import OutboxEvent
from app.models.product import Product
from app.models.store import Store
from app.models.store_stock import StoreStock
from app.schemas.order import OrderCreate


class StoreNotFoundError(Exception):
    """Le magasin demandé n'existe pas ou n'est plus actif."""


class ProductNotFoundError(Exception):
    """Au moins un produit demandé n'existe pas ou n'est plus actif."""


class InsufficientStockError(Exception):
    """La quantité disponible est inférieure à la quantité demandée."""


def create_customer_order(
    db: Session,
    *,
    customer_sub: str,
    order_data: OrderCreate,
) -> Order:
    """Créer une commande et réserver son stock dans une transaction unique.

    Les UPDATE conditionnels sont exécutés dans l'ordre des identifiants produit :
    PostgreSQL verrouille chaque ligne et réévalue la condition de quantité après
    l'attente éventuelle d'une autre transaction. Cela évite les stocks négatifs
    et réduit le risque d'interblocage pour les commandes multi-articles.
    """
    with db.begin():
        store = db.scalar(
            select(Store).where(
                Store.id == order_data.store_id,
                Store.is_active.is_(True),
            )
        )
        if store is None:
            raise StoreNotFoundError

        product_ids = [item.product_id for item in order_data.items]
        products = {
            product.id: product
            for product in db.scalars(
                select(Product).where(
                    Product.id.in_(product_ids),
                    Product.is_active.is_(True),
                )
            ).all()
        }
        if len(products) != len(product_ids):
            raise ProductNotFoundError

        quantities = {item.product_id: item.quantity for item in order_data.items}

        for product_id in sorted(product_ids, key=str):
            quantity = quantities[product_id]
            reservation = db.execute(
                update(StoreStock)
                .where(
                    StoreStock.store_id == store.id,
                    StoreStock.product_id == product_id,
                    StoreStock.quantity >= quantity,
                )
                .values(
                    quantity=StoreStock.quantity - quantity,
                    updated_at=func.now(),
                )
            )
            if reservation.rowcount != 1:
                raise InsufficientStockError(products[product_id].sku)

        order_items = []
        total_amount = Decimal("0.00")
        for requested_item in order_data.items:
            product = products[requested_item.product_id]
            line_total = product.price * requested_item.quantity
            total_amount += line_total
            order_items.append(
                OrderItem(
                    product_id=product.id,
                    sku_snapshot=product.sku,
                    product_name_snapshot=product.name,
                    unit_price=product.price,
                    quantity=requested_item.quantity,
                    line_total=line_total,
                )
            )

        order = Order(
            customer_sub=customer_sub,
            store_id=store.id,
            status="PENDING_PAYMENT",
            total_amount=total_amount,
            currency="EUR",
            items=order_items,
        )
        db.add(order)
        # SQLAlchemy génère l'UUID lors du flush ; il faut donc persister la
        # commande dans la transaction avant de construire l'événement Outbox.
        db.flush()
        db.add(
            OutboxEvent(
                event_type="order.created",
                schema_version=1,
                aggregate_type="order",
                aggregate_id=order.id,
                payload={
                    "order_id": str(order.id),
                    "store_id": str(store.id),
                    "status": order.status,
                    "total_amount": format(total_amount, ".2f"),
                    "currency": order.currency,
                    "item_count": len(order_items),
                },
            )
        )
        db.flush()
        order_id = order.id

    created_order = db.scalar(
        select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    )
    if created_order is None:
        raise RuntimeError("La commande créée n'a pas pu être relue.")
    return created_order


def list_customer_orders(
    db: Session,
    *,
    customer_sub: str,
    limit: int,
    offset: int,
) -> list[Order]:
    """Lister uniquement les commandes du client authentifié."""
    statement = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.customer_sub == customer_sub)
        .order_by(Order.created_at.desc(), Order.id.desc())
        .offset(offset)
        .limit(limit)
    )
    return list(db.scalars(statement).all())


def get_customer_order(
    db: Session,
    *,
    customer_sub: str,
    order_id: UUID,
) -> Order | None:
    """Lire une commande uniquement si elle appartient au client authentifié."""
    statement = (
        select(Order)
        .options(selectinload(Order.items))
        .where(
            Order.id == order_id,
            Order.customer_sub == customer_sub,
        )
    )
    return db.scalar(statement)
