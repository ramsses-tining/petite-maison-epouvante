#!/usr/bin/env python3
"""Vérification d'intégration du relais Outbox, du consumer et de la DLQ."""

from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path
from uuid import uuid4
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from kafka import KafkaConsumer
from sqlalchemy import select

from app.db.session import SessionLocal
from app.events.config import (
    get_dead_letter_topic,
    get_orders_topic,
)
from app.events.kafka_client import create_producer
from app.models.order_event_audit import OrderEventAudit
from app.models.outbox_event import OutboxEvent


METRICS_URL = os.environ.get(
    "KAFKA_CONSUMER_METRICS_URL",
    "http://127.0.0.1:9109/metrics",
)
TIMEOUT_SECONDS = 90


def read_metric(name: str) -> float:
    """Lire une métrique Prometheus exposée par le consumer."""
    with urlopen(METRICS_URL, timeout=5) as response:
        payload = response.read().decode("utf-8")
    match = re.search(rf"^{re.escape(name)}(?:\{{[^}}]*\}})?\s+([0-9.eE+-]+)$", payload, re.MULTILINE)
    return float(match.group(1)) if match else 0.0


def wait_until(predicate: object, description: str) -> None:
    """Attendre une condition d'intégration ou échouer avec un diagnostic court."""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        if predicate():  # type: ignore[operator]
            return
        time.sleep(1)
    raise SystemExit(f"Délai dépassé pendant le test Kafka : {description}")


def main() -> int:
    """Créer un événement Outbox, vérifier sa diffusion et son traitement idempotent."""
    order_id = uuid4()
    event_id = uuid4()
    payload = {
        "order_id": str(order_id),
        "store_id": str(uuid4()),
        "status": "PENDING_PAYMENT",
        "total_amount": "12.50",
        "currency": "EUR",
        "item_count": 1,
    }
    with SessionLocal.begin() as session:
        session.add(
            OutboxEvent(
                id=event_id,
                event_type="order.created",
                schema_version=1,
                aggregate_type="order",
                aggregate_id=order_id,
                payload=payload,
            )
        )

    def outbox_published() -> bool:
        with SessionLocal() as session:
            event = session.get(OutboxEvent, event_id)
            return event is not None and event.published_at is not None

    wait_until(outbox_published, "accusé Kafka et published_at Outbox")

    def audit_persisted() -> bool:
        with SessionLocal() as session:
            return session.get(OrderEventAudit, event_id) is not None

    wait_until(audit_persisted, "écriture idempotente dans order_event_audit")

    duplicate_before = read_metric("pme_order_events_duplicated_total")
    producer = create_producer(client_id="pme-kafka-ci-test")
    try:
        duplicate_envelope = {
            "event_id": str(event_id),
            "event_type": "order.created",
            "schema_version": 1,
            "aggregate_type": "order",
            "aggregate_id": str(order_id),
            "occurred_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "payload": payload,
        }
        producer.send(
            get_orders_topic(),
            key=str(order_id).encode("ascii"),
            value=json.dumps(duplicate_envelope).encode("utf-8"),
        ).get(timeout=30)
    finally:
        producer.flush(timeout=10)
        producer.close(timeout=10)

    wait_until(
        lambda: read_metric("pme_order_events_duplicated_total") > duplicate_before,
        "détection d'un event_id déjà consommé",
    )

    dlq_consumer = KafkaConsumer(
        get_dead_letter_topic(),
        bootstrap_servers=os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
        group_id=f"pme-kafka-ci-dlq-{uuid4()}",
        enable_auto_commit=False,
        auto_offset_reset="latest",
        max_poll_records=1,
    )
    try:
        deadline = time.monotonic() + 30
        while not dlq_consumer.assignment() and time.monotonic() < deadline:
            dlq_consumer.poll(timeout_ms=250)
        if not dlq_consumer.assignment():
            raise SystemExit("Le client de test n'a pas obtenu de partition DLQ.")

        producer = create_producer(client_id="pme-kafka-ci-invalid-test")
        try:
            producer.send(
                get_orders_topic(),
                key=str(uuid4()).encode("ascii"),
                value=b"not-json",
            ).get(timeout=30)
        finally:
            producer.flush(timeout=10)
            producer.close(timeout=10)

        found_dead_letter = False
        deadline = time.monotonic() + TIMEOUT_SECONDS
        while time.monotonic() < deadline and not found_dead_letter:
            for messages in dlq_consumer.poll(timeout_ms=1_000, max_records=1).values():
                for message in messages:
                    found_dead_letter = message.value == b"not-json"
                    if found_dead_letter:
                        break
        if not found_dead_letter:
            raise SystemExit("Le message invalide n'a pas été retrouvé dans la DLQ.")
    finally:
        dlq_consumer.close()

    print("Kafka vérifié : Outbox publiée, audit idempotent, duplication ignorée et DLQ opérationnelle.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
