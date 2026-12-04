"""Tests unitaires du consommateur Kafka idempotent."""

import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.events.contracts import parse_order_created_event
from app.events.order_audit_consumer import (
    handle_record,
    persist_order_event,
    retry_attempt,
)
from app.events.retry_policy import consumer_retry_delay_seconds
from app.models.order_event_audit import OrderEventAudit


class CompletedFuture:
    """Future simulé qui accuse réception du message."""

    def get(self, timeout: int | None = None) -> str:
        return "ack"


class FakeProducer:
    """Producteur de test qui conserve les envois effectués."""

    def __init__(self) -> None:
        self.records: list[dict[str, object]] = []

    def send(self, topic: str, **kwargs: object) -> CompletedFuture:
        self.records.append({"topic": topic, **kwargs})
        return CompletedFuture()


@pytest.fixture
def session_factory() -> sessionmaker[Session]:
    """Créer une base SQLite isolée pour les tests du consommateur."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    engine.dispose()


def build_envelope() -> dict[str, object]:
    """Construire une enveloppe valide pour un événement de commande."""
    order_id = uuid4()
    return {
        "event_id": str(uuid4()),
        "event_type": "order.created",
        "schema_version": 1,
        "aggregate_type": "order",
        "aggregate_id": str(order_id),
        "occurred_at": datetime.now(UTC).isoformat(),
        "payload": {
            "order_id": str(order_id),
            "store_id": str(uuid4()),
            "status": "PENDING_PAYMENT",
            "total_amount": "12.50",
            "currency": "EUR",
            "item_count": 1,
        },
    }


def encode_envelope(envelope: dict[str, object]) -> bytes:
    return json.dumps(envelope).encode("utf-8")


def test_contract_rejects_mismatched_order_id() -> None:
    envelope = build_envelope()
    envelope["payload"]["order_id"] = str(uuid4())  # type: ignore[index]

    with pytest.raises(ValueError, match="ne correspond pas"):
        parse_order_created_event(encode_envelope(envelope))


def test_order_audit_is_idempotent(session_factory: sessionmaker[Session]) -> None:
    envelope = parse_order_created_event(encode_envelope(build_envelope()))

    assert persist_order_event(session_factory, envelope) is True
    assert persist_order_event(session_factory, envelope) is False

    with session_factory() as session:
        count = session.scalar(select(func.count()).select_from(OrderEventAudit))
    assert count == 1


def test_consumer_republishes_transient_database_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    envelope = build_envelope()
    record = SimpleNamespace(
        topic="orders.created.v1",
        partition=0,
        offset=1,
        key=b"order-1",
        value=encode_envelope(envelope),
        headers=None,
    )
    producer = FakeProducer()

    def fail_persist(_factory: object, _envelope: object) -> bool:
        raise SQLAlchemyError("database temporarily unavailable")

    monkeypatch.setattr(
        "app.events.order_audit_consumer.persist_order_event",
        fail_persist,
    )
    outcome = handle_record(record, sessionmaker(), producer)

    assert outcome == "retried"
    published = producer.records[0]
    assert published["topic"] == "orders.created.retry.v1"
    assert ("x-retry-attempt", b"1") in published["headers"]


def test_consumer_routes_invalid_message_to_dead_letter() -> None:
    record = SimpleNamespace(
        topic="orders.created.v1",
        partition=0,
        offset=1,
        key=b"order-1",
        value=b"not-json",
        headers=None,
    )
    producer = FakeProducer()

    outcome = handle_record(record, sessionmaker(), producer)

    assert outcome == "dead_lettered"
    assert producer.records[0]["topic"] == "orders.created.dlq.v1"
    assert any(name == "x-dead-letter-reason" for name, _ in producer.records[0]["headers"])


def test_retry_attempt_rejects_negative_headers() -> None:
    with pytest.raises(ValueError, match="positif"):
        retry_attempt([("x-retry-attempt", b"-1")])


def test_retry_policy_uses_capped_exponential_backoff() -> None:
    assert [consumer_retry_delay_seconds(n) for n in range(1, 7)] == [1, 2, 4, 8, 16, 32]
    assert consumer_retry_delay_seconds(20) == 60
