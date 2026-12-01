"""Association entre un magasin et le stock d'un produit."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class StoreStock(Base):
    """Quantité d'un produit détenue par un magasin."""

    __tablename__ = "store_stocks"
    __table_args__ = (
        CheckConstraint("quantity >= 0", name="ck_store_stocks_quantity_non_negative"),
    )

    store_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("stores.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    product_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("products.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    quantity: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default=text("0"),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )
