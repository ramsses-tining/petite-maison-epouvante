"""Tests unitaires des contrats et workers Kafka."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.events.contracts import parse_order_created_event, serialize_outbox_event
from app.events.order_audit_consumer import (
    handle_record,
    persist_order_event,
)
from app.events.outbox_relay import publish_one_pending_event
from app.events.retry_policy import (
    consumer_retry_delay_seconds,
    outbox_retry_delay_seconds,
)
from app.models import OrderEventAudit, OutboxEvent


class CompletedFuture:
    """Futur simulé qui accuse réception du message."""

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
    """Créer une base SQLite isolée pour les tests des workers."""
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    yield factory
    engine.dispose()


def build_envelope(
    event_id: object | None = None,
    order_id: object | None = None,
) -> dict[str, object]:
    """Construire une enveloppe valide pour un événement de commande."""
    event_uuid = event_id or uuid4()
    aggregate_uuid = order_id or uuid4()
    return {
        "event_id": str(event_uuid),
        "event_type": "order.created",
        "schema_version": 1,
        "aggregate_type": "order",
        "aggregate_id": str(aggregate_uuid),
        "occurred_at": datetime.now(UTC).isoformat(),
        "payload": {
            "order_id": str(aggregate_uuid),
            "store_id": str(uuid4()),
            "status": "PENDING_PAYMENT",
            "total_amount": "12.50",
            "currency": "EUR",
            "item_count": 1,
        },
    }


def encode_envelope(envelope: dict[str, object]) -> bytes:
    """Encoder une enveloppe JSON pour un record Kafka simulé."""
    import json

    return json.dumps(envelope).encode("utf-8")


def test_event_contract_serializes_outbox_envelope() -> None:
    order_id = uuid4()
    event = OutboxEvent(
        id=uuid4(),
        event_type="order.created",
        schema_version=1,
        aggregate_type="order",
        aggregate_id=order_id,
        payload=build_envelope(order_id=order_id)["payload"],
        created_at=datetime.now(UTC),
    )
    parsed = parse_order_created_event(serialize_outbox_event(event))

    assert parsed["event_type"] == "order.created"
    assert parsed["aggregate_id"] == event.aggregate_id
    assert parsed["payload"] == event.payload


def test_event_contract_rejects_mismatched_order_id() -> None:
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


def test_relay_marks_published_only_after_broker_ack(
    session_factory: sessionmaker[Session],
) -> None:
    event = OutboxEvent(
        event_type="order.created",
        schema_version=1,
        aggregate_type="order",
        aggregate_id=uuid4(),
        payload=build_envelope()["payload"],
    )
    with session_factory.begin() as session:
        session.add(event)
        session.flush()
        event_id = event.id
        assert event.created_at is not None

    producer = FakeProducer()
    outcome = publish_one_pending_event(session_factory, producer)

    assert outcome == "published"
    assert producer.records[0]["topic"] == "orders.created.v1"
    assert producer.records[0]["key"] == str(event.aggregate_id).encode("ascii")
    with session_factory() as session:
        stored = session.get(OutboxEvent, event_id)
        assert stored is not None
        assert stored.published_at is not None
        assert stored.attempts == 0


def test_relay_keeps_event_pending_after_publish_failure(
    session_factory: sessionmaker[Session],
) -> None:
    event = OutboxEvent(
        event_type="order.created",
        schema_version=1,
        aggregate_type="order",
        aggregate_id=uuid4(),
        payload=build_envelope()["payload"],
    )
    with session_factory.begin() as session:
        session.add(event)
        session.flush()
        event_id = event.id

    class FailedFuture:
        def get(self, timeout: int | None = None) -> None:
            raise TimeoutError("broker not available")

    class FailedProducer:
        def send(self, _topic: str, **_kwargs: object) -> FailedFuture:
            return FailedFuture()

    now = datetime.now(UTC)
    outcome = publish_one_pending_event(session_factory, FailedProducer(), now=now)

    assert outcome == "retry_scheduled"
    with session_factory() as session:
        stored = session.get(OutboxEvent, event_id)
        assert stored is not None
        assert stored.published_at is None
        assert stored.attempts == 1
        assert stored.next_attempt_at is not None
        assert stored.next_attempt_at.replace(tzinfo=UTC) == now + timedelta(seconds=5)
        assert stored.last_error is not None
        assert "TimeoutError" in stored.last_error


def test_retry_policy_uses_capped_exponential_backoff() -> None:
    assert [consumer_retry_delay_seconds(n) for n in range(1, 7)] == [1, 2, 4, 8, 16, 32]
    assert outbox_retry_delay_seconds(1) == 5
    assert outbox_retry_delay_seconds(10) == 300


def test_consumer_republishes_transient_database_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    envelope = build_envelope()
    record = SimpleNamespace(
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
    headers = published["headers"]
    assert ("x-retry-attempt", b"1") in headers


def test_consumer_routes_invalid_message_to_dead_letter() -> None:
    record = SimpleNamespace(key=b"order-1", value=b"not-json", headers=None)
    producer = FakeProducer()

    outcome = handle_record(record, sessionmaker(), producer)

    assert outcome == "dead_lettered"
    assert producer.records[0]["topic"] == "orders.created.dlq.v1"
    assert any(name == "x-dead-letter-reason" for name, _ in producer.records[0]["headers"])
