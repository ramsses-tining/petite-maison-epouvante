"""Schémas d'entrée et de sortie pour l'administration du catalogue et des stocks."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AdminProductCreate(BaseModel):
    """Données nécessaires à la création d'un produit."""

    sku: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=180)
    description: str | None = Field(default=None, max_length=5000)
    price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    currency: str = Field(default="EUR", min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")

    @field_validator("sku", "name", mode="before")
    @classmethod
    def trim_required_text(cls, value: object) -> object:
        """Supprimer les espaces périphériques des champs obligatoires."""
        return value.strip() if isinstance(value, str) else value

    @field_validator("description", mode="before")
    @classmethod
    def trim_description(cls, value: object) -> object:
        """Normaliser une description vide en valeur nulle."""
        if isinstance(value, str):
            cleaned = value.strip()
            return cleaned or None
        return value


class AdminProductUpdate(AdminProductCreate):
    """Remplacement contrôlé des informations d'un produit existant."""

    currency: str = Field(min_length=3, max_length=3, pattern=r"^[A-Z]{3}$")
    is_active: bool


class StockAdjustmentCreate(BaseModel):
    """Variation de stock signée et motivée."""

    delta: int = Field(ge=-1_000_000, le=1_000_000)
    reason: str = Field(min_length=3, max_length=200)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value: object) -> object:
        """Supprimer les espaces inutiles du motif."""
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def require_non_zero_delta(self) -> "StockAdjustmentCreate":
        """Refuser un ajustement qui ne modifie pas le stock."""
        if self.delta == 0:
            raise ValueError("La variation de stock doit être différente de zéro.")
        if not self.reason:
            raise ValueError("Le motif de l'ajustement est obligatoire.")
        return self


class AdminStockRead(BaseModel):
    """Quantité d'un produit dans un magasin."""

    store_id: UUID
    product_id: UUID
    sku: str
    product_name: str
    is_active: bool
    quantity: int
    updated_at: datetime


class StockMovementRead(BaseModel):
    """Ligne d'audit d'un mouvement de stock."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    store_id: UUID
    product_id: UUID
    delta: int
    quantity_before: int
    quantity_after: int
    reason: str
    actor_sub: str
    created_at: datetime
