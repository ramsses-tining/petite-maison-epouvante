"""Outil CI vérifiant la reprise de l'Outbox après démarrage de Kafka."""

from __future__ import annotations

import argparse
import json
import os
from time import monotonic, sleep
from uuid import UUID, uuid4

from kafka import KafkaConsumer
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.outbox_event import OutboxEvent


def seed_event() -> str:
    """Créer un événement Outbox sans broker pour simuler Kafka indisponible."""
    aggregate_id = uuid4()
    with SessionLocal() as session:
        event = OutboxEvent(
            event_type="order.created",
            schema_version=1,
            aggregate_type="order",
            aggregate_id=aggregate_id,
            payload={
                "order_id": str(aggregate_id),
                "store_id": "00000000-0000-0000-0000-000000000001",
                "status": "PENDING_PAYMENT",
                "total_amount": "12.50",
                "currency": "EUR",
                "item_count": 1,
            },
        )
        session.add(event)
        session.flush()
        event_id = str(event.id)
        session.commit()
    print(event_id)
    return event_id


def _load_aggregate_id(event_id: UUID) -> UUID:
    with SessionLocal() as session:
        aggregate_id = session.scalar(
            select(OutboxEvent.aggregate_id).where(OutboxEvent.id == event_id)
        )
    if aggregate_id is None:
        raise SystemExit(f"Événement de test introuvable : {event_id}")
    return aggregate_id


def verify_published_event(event_id: str) -> None:
    """Attendre l'ACK enregistré puis lire le message depuis le topic Kafka."""
    parsed_event_id = UUID(event_id)
    deadline = monotonic() + 60
    while monotonic() < deadline:
        with SessionLocal() as session:
            published_at = session.scalar(
                select(OutboxEvent.published_at).where(OutboxEvent.id == parsed_event_id)
            )
        if published_at is not None:
            break
        sleep(1)
    else:
        raise SystemExit(f"L'événement {event_id} n'a pas été publié depuis l'Outbox.")

    bootstrap_servers = [
        item.strip()
        for item in os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:19092").split(",")
        if item.strip()
    ]
    topic = os.environ.get("KAFKA_TOPIC_ORDERS_CREATED", "orders.created.v1")
    aggregate_id = _load_aggregate_id(parsed_event_id)
    consumer = KafkaConsumer(
        bootstrap_servers=bootstrap_servers,
        group_id=f"pme-outbox-smoke-{uuid4()}",
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        request_timeout_ms=10_000,
        api_version_auto_timeout_ms=10_000,
        max_poll_records=100,
    )
    consumer.subscribe([topic])
    found = False
    try:
        deadline = monotonic() + 45
        while monotonic() < deadline and not found:
            records = consumer.poll(timeout_ms=1000, max_records=100)
            for messages in records.values():
                for message in messages:
                    if message.key != str(aggregate_id).encode("utf-8"):
                        continue
                    envelope = json.loads(message.value.decode("utf-8"))
                    if envelope.get("event_id") == event_id:
                        found = True
                        break
                if found:
                    break
    finally:
        consumer.close(autocommit=False, timeout_ms=10_000)

    if not found:
        raise SystemExit(
            f"L'événement {event_id} est marqué publié mais aucun message correspondant "
            f"n'a été lu dans {topic}."
        )

    with SessionLocal() as session:
        event = session.get(OutboxEvent, parsed_event_id)
        if event is not None:
            session.delete(event)
            session.commit()
    print(f"Événement {event_id} confirmé dans Kafka ({topic}).")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed", "verify"))
    parser.add_argument("event_id", nargs="?")
    args = parser.parse_args()
    if args.action == "seed":
        seed_event()
        return
    if not args.event_id:
        parser.error("verify nécessite event_id.")
    verify_published_event(args.event_id)


if __name__ == "__main__":
    main()
