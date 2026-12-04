"""Contrat JSON versionné des événements de commande."""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.models.outbox_event import OutboxEvent

EVENT_TYPE_ORDER_CREATED = "order.created"
EVENT_SCHEMA_VERSION = 1


def serialize_outbox_event(event: OutboxEvent) -> bytes:
    """Sérialiser une ligne Outbox en enveloppe JSON UTF-8 stable."""
    if event.created_at is None:
        raise ValueError("L'événement Outbox doit avoir une date de création.")

    occurred_at = event.created_at
    if occurred_at.tzinfo is None:
        occurred_at = occurred_at.replace(tzinfo=UTC)

    envelope = {
        "event_id": str(event.id),
        "event_type": event.event_type,
        "schema_version": event.schema_version,
        "aggregate_type": event.aggregate_type,
        "aggregate_id": str(event.aggregate_id),
        "occurred_at": occurred_at.astimezone(UTC).isoformat(),
        "payload": event.payload,
    }
    return json.dumps(
        envelope,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def parse_order_created_event(raw_value: bytes) -> dict[str, Any]:
    """Valider l'enveloppe order.created avant toute écriture métier."""
    try:
        envelope = json.loads(raw_value.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("Le message n'est pas un document JSON UTF-8 valide.") from exc

    if not isinstance(envelope, dict):
        raise ValueError("L'enveloppe Kafka doit être un objet JSON.")

    required = {
        "event_id",
        "event_type",
        "schema_version",
        "aggregate_type",
        "aggregate_id",
        "occurred_at",
        "payload",
    }
    missing = required - envelope.keys()
    if missing:
        raise ValueError(f"Champs d'enveloppe manquants : {', '.join(sorted(missing))}.")

    try:
        envelope["event_id"] = UUID(str(envelope["event_id"]))
        envelope["aggregate_id"] = UUID(str(envelope["aggregate_id"]))
        occurred_at = datetime.fromisoformat(
            str(envelope["occurred_at"]).replace("Z", "+00:00")
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("Identifiant ou date d'événement invalide.") from exc

    if occurred_at.tzinfo is None:
        raise ValueError("occurred_at doit inclure un fuseau horaire.")
    if envelope["event_type"] != EVENT_TYPE_ORDER_CREATED:
        raise ValueError("Type d'événement non pris en charge.")
    if type(envelope["schema_version"]) is not int:
        raise ValueError("schema_version doit être un entier.")
    if envelope["schema_version"] != EVENT_SCHEMA_VERSION:
        raise ValueError("Version de schéma order.created non prise en charge.")
    if envelope["aggregate_type"] != "order":
        raise ValueError("aggregate_type doit être 'order'.")

    payload = envelope["payload"]
    if not isinstance(payload, dict):
        raise ValueError("Le payload de commande doit être un objet JSON.")

    for field in ("order_id", "store_id", "status", "total_amount", "currency", "item_count"):
        if field not in payload:
            raise ValueError(f"Champ de payload manquant : {field}.")

    if str(payload["order_id"]) != str(envelope["aggregate_id"]):
        raise ValueError("order_id ne correspond pas à aggregate_id.")
    if type(payload["item_count"]) is not int or payload["item_count"] < 1:
        raise ValueError("item_count doit être un entier positif.")

    envelope["occurred_at"] = occurred_at.astimezone(UTC)
    return envelope
