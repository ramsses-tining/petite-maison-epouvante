"""Tests unitaires du relais de publication Kafka pour l'Outbox."""

import json
import pytest
from collections.abc import Generator
from typing import Any
from uuid import uuid4

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.outbox_event import OutboxEvent
from app.workers.outbox_relay import publish_pending_batch, serialize_event


@pytest.fixture
def outbox_session_factory() -> Generator[sessionmaker[Session], None, None]:
    """Fournir une base SQLite isolée pour tester le relais sans broker."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    try:
        yield factory
    finally:
        engine.dispose()


class FakeFuture:
    """Future de livraison minimal pour les tests."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    def get(self, timeout: float | None = None) -> object:
        if self.error is not None:
            raise self.error
        return object()


class FakeProducer:
    """Capturer les envois sans démarrer Kafka."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.messages: list[dict[str, Any]] = []

    def send(self, topic: str, *, key: bytes, value: bytes) -> FakeFuture:
        self.messages.append({"topic": topic, "key": key, "value": value})
        return FakeFuture(self.error)


def add_outbox_event(factory: sessionmaker[Session]) -> OutboxEvent:
    """Insérer un événement de commande en attente."""
    aggregate_id = uuid4()
    with factory() as session:
        event = OutboxEvent(
            event_type="order.created",
            schema_version=1,
            aggregate_type="order",
            aggregate_id=aggregate_id,
            payload={
                "order_id": str(aggregate_id),
                "status": "PENDING_PAYMENT",
                "total_amount": "10.00",
                "currency": "EUR",
                "item_count": 1,
            },
        )
        session.add(event)
        session.flush()
        event_id = event.id
        session.commit()
    with factory() as session:
        result = session.get(OutboxEvent, event_id)
        assert result is not None
        return result


def test_relay_waits_for_ack_and_uses_aggregate_as_partition_key(
    outbox_session_factory: sessionmaker[Session],
) -> None:
    event = add_outbox_event(outbox_session_factory)
    producer = FakeProducer()

    result = publish_pending_batch(
        outbox_session_factory,
        producer,
        topic="orders.created.v1",
        batch_size=10,
        delivery_timeout_seconds=5,
    )

    assert result.attempted == 1
    assert result.published == 1
    assert result.failed is False
    assert len(producer.messages) == 1
    message = producer.messages[0]
    assert message["topic"] == "orders.created.v1"
    assert message["key"] == str(event.aggregate_id).encode("utf-8")
    envelope = json.loads(message["value"].decode("utf-8"))
    assert envelope["event_id"] == str(event.id)
    assert envelope["event_type"] == "order.created"
    assert envelope["schema_version"] == 1
    assert envelope["aggregate_id"] == str(event.aggregate_id)
    assert envelope["payload"] == event.payload

    with outbox_session_factory() as session:
        stored = session.get(OutboxEvent, event.id)
        assert stored is not None
        assert stored.published_at is not None
        assert stored.attempts == 1
        assert stored.last_error is None


def test_failed_delivery_keeps_event_pending_and_records_error_for_retry(
    outbox_session_factory: sessionmaker[Session],
) -> None:
    event = add_outbox_event(outbox_session_factory)
    producer = FakeProducer(RuntimeError("broker unavailable"))

    failed = publish_pending_batch(
        outbox_session_factory,
        producer,
        topic="orders.created.v1",
        batch_size=10,
        delivery_timeout_seconds=5,
    )

    assert failed.attempted == 1
    assert failed.published == 0
    assert failed.failed is True
    with outbox_session_factory() as session:
        stored = session.get(OutboxEvent, event.id)
        assert stored is not None
        assert stored.published_at is None
        assert stored.attempts == 1
        assert "broker unavailable" in (stored.last_error or "")

    producer.error = None
    recovered = publish_pending_batch(
        outbox_session_factory,
        producer,
        topic="orders.created.v1",
        batch_size=10,
        delivery_timeout_seconds=5,
    )

    assert recovered.published == 1
    assert recovered.failed is False
    with outbox_session_factory() as session:
        stored = session.get(OutboxEvent, event.id)
        assert stored is not None
        assert stored.published_at is not None
        assert stored.attempts == 2
        assert stored.last_error is None


def test_empty_outbox_does_not_send_messages(
    outbox_session_factory: sessionmaker[Session],
) -> None:
    producer = FakeProducer()

    result = publish_pending_batch(
        outbox_session_factory,
        producer,
        topic="orders.created.v1",
    )

    assert result.attempted == 0
    assert result.published == 0
    assert result.failed is False
    assert producer.messages == []


def test_serialized_outbox_event_uses_versioned_envelope(
    outbox_session_factory: sessionmaker[Session],
) -> None:
    event = add_outbox_event(outbox_session_factory)
    payload = json.loads(serialize_event(event).decode("utf-8"))

    assert payload == {
        "aggregate_id": str(event.aggregate_id),
        "aggregate_type": "order",
        "event_id": str(event.id),
        "event_type": "order.created",
        "occurred_at": event.created_at.isoformat(),
        "payload": event.payload,
        "schema_version": 1,
    }
