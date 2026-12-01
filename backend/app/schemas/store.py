"""Schémas publics de lecture des magasins et de leur disponibilité."""

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class StoreRead(BaseModel):
    """Informations d'un magasin visibles dans l'API."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    city: str
    is_active: bool
    created_at: datetime


class StoreAvailabilityRead(BaseModel):
    """Disponibilité d'un produit dans un magasin."""

    store_id: UUID
    store_code: str
    store_name: str
    product_id: UUID
    sku: str
    product_name: str
    quantity: int
    available: bool
