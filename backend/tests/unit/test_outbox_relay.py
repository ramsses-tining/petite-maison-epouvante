"""Tests unitaires du relais de publication Kafka pour l'Outbox."""

import json
import sys
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.models.outbox_event import OutboxEvent
from app.ops import kafka_outbox_smoke
from app.workers import outbox_relay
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


class NullHealthServer:
    def shutdown(self) -> None:
        pass

    def server_close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def disable_http_worker_health_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        outbox_relay,
        "start_worker_health_server",
        lambda *_args, **_kwargs: NullHealthServer(),
    )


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
    retry_start = datetime.now(UTC)

    failed = publish_pending_batch(
        outbox_session_factory,
        producer,
        topic="orders.created.v1",
        batch_size=10,
        delivery_timeout_seconds=5,
        now=retry_start,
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
        assert stored.next_attempt_at is not None
        assert stored.next_attempt_at.replace(tzinfo=UTC) == retry_start + timedelta(seconds=5)

    producer.error = None
    before_retry = publish_pending_batch(
        outbox_session_factory,
        producer,
        topic="orders.created.v1",
        batch_size=10,
        delivery_timeout_seconds=5,
        now=retry_start + timedelta(seconds=4),
    )
    assert before_retry.attempted == 0
    assert before_retry.published == 0

    recovered = publish_pending_batch(
        outbox_session_factory,
        producer,
        topic="orders.created.v1",
        batch_size=10,
        delivery_timeout_seconds=5,
        now=retry_start + timedelta(seconds=5),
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


def test_outbox_smoke_seed_creates_a_persisted_event(
    outbox_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(kafka_outbox_smoke, "SessionLocal", outbox_session_factory)

    event_id = kafka_outbox_smoke.seed_event()

    with outbox_session_factory() as session:
        event = session.get(OutboxEvent, UUID(event_id))
        assert event is not None
        assert event.event_type == "order.created"
        assert event.published_at is None


def test_outbox_smoke_verifies_kafka_message_and_removes_sentinel(
    outbox_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = add_outbox_event(outbox_session_factory)
    with outbox_session_factory() as session:
        stored = session.get(OutboxEvent, event.id)
        assert stored is not None
        stored.published_at = datetime.now(UTC)
        session.commit()

    class FakeMessage:
        key = str(event.aggregate_id).encode("utf-8")
        value = json.dumps(
            {
                "event_id": str(event.id),
                "event_type": "order.created",
                "schema_version": 1,
            }
        ).encode("utf-8")

    class FakeConsumer:
        def __init__(self, **kwargs: Any) -> None:
            self.options = kwargs
            self.polled = False
            self.closed = False

        def subscribe(self, _topics: list[str]) -> None:
            pass

        def poll(self, *, timeout_ms: int, max_records: int) -> dict[str, list[FakeMessage]]:
            assert timeout_ms == 1000
            assert max_records == 100
            if self.polled:
                return {}
            self.polled = True
            return {"orders.created.v1": [FakeMessage()]}

        def close(self, *, autocommit: bool, timeout_ms: int) -> None:
            assert autocommit is False
            assert timeout_ms == 10_000
            self.closed = True

    consumer = FakeConsumer()

    def build_fake_consumer(**kwargs: Any) -> FakeConsumer:
        consumer.options.update(kwargs)
        return consumer

    monkeypatch.setattr(kafka_outbox_smoke, "SessionLocal", outbox_session_factory)
    monkeypatch.setattr(kafka_outbox_smoke, "KafkaConsumer", build_fake_consumer)
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:19092")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_CREATED", "orders.created.v1")

    kafka_outbox_smoke.verify_published_event(str(event.id))

    assert consumer.closed is True
    assert consumer.options["security_protocol"] == "PLAINTEXT"
    with outbox_session_factory() as session:
        assert session.get(OutboxEvent, event.id) is None


def test_worker_environment_parsers_validate_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OUTBOX_BATCH_SIZE", "15")
    monkeypatch.setenv("OUTBOX_POLL_INTERVAL_SECONDS", "3.5")

    assert outbox_relay._positive_int("OUTBOX_BATCH_SIZE", "20") == 15
    assert outbox_relay._positive_float("OUTBOX_POLL_INTERVAL_SECONDS", "2") == 3.5

    monkeypatch.setenv("OUTBOX_BATCH_SIZE", "0")
    with pytest.raises(ValueError, match="supérieur ou égal à 1"):
        outbox_relay._positive_int("OUTBOX_BATCH_SIZE", "20")

    monkeypatch.setenv("OUTBOX_POLL_INTERVAL_SECONDS", "0")
    with pytest.raises(ValueError, match="strictement positif"):
        outbox_relay._positive_float("OUTBOX_POLL_INTERVAL_SECONDS", "2")


def test_worker_delegates_to_shared_idempotent_sasl_producer_factory(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    def fake_create_producer(**kwargs: Any) -> object:
        captured.update(kwargs)
        return object()

    monkeypatch.setattr(outbox_relay, "create_producer", fake_create_producer)
    outbox_relay._build_producer(["kafka:19092"], 30_000)

    assert captured["bootstrap_servers"] == ["kafka:19092"]
    assert captured["client_id"] == "petite-maison-epouvante-outbox-relay"
    assert captured["request_timeout_ms"] == 10_000
    assert captured["delivery_timeout_ms"] == 30_000
    assert captured["max_block_ms"] == 10_000
    assert captured["linger_ms"] == 5


def test_worker_rejects_invalid_batch_or_delivery_timeout(
    outbox_session_factory: sessionmaker[Session],
) -> None:
    producer = FakeProducer()
    with pytest.raises(ValueError, match="batch_size"):
        publish_pending_batch(
            outbox_session_factory,
            producer,
            topic="orders.created.v1",
            batch_size=0,
        )
    with pytest.raises(ValueError, match="delivery_timeout_seconds"):
        publish_pending_batch(
            outbox_session_factory,
            producer,
            topic="orders.created.v1",
            delivery_timeout_seconds=0,
        )


def test_worker_main_rejects_empty_bootstrap_configuration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", " , ")
    with pytest.raises(ValueError, match="ne peut pas être vide"):
        outbox_relay.main()


def test_worker_main_publishes_and_closes_producer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeStopEvent:
        stopped = False

        def is_set(self) -> bool:
            return self.stopped

        def set(self) -> None:
            self.stopped = True

        def wait(self, _delay: float) -> None:
            self.stopped = True

    class ClosableProducer:
        closed = False

        def partitions_for(self, _topic: str) -> set[int]:
            return {0}

        def close(self, *, timeout: float) -> None:
            assert timeout == 30.0
            self.closed = True

    stop_event = FakeStopEvent()
    producer = ClosableProducer()

    def publish(*_args: Any, **_kwargs: Any) -> outbox_relay.BatchResult:
        stop_event.set()
        return outbox_relay.BatchResult(attempted=1, published=1, failed=False)

    monkeypatch.setattr(outbox_relay, "Event", lambda: stop_event)
    monkeypatch.setattr(outbox_relay.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(outbox_relay, "_build_producer", lambda *_args: producer)
    monkeypatch.setattr(outbox_relay, "publish_pending_batch", publish)
    monkeypatch.setenv("KAFKA_DELIVERY_TIMEOUT_SECONDS", "30")
    monkeypatch.setenv("OUTBOX_POLL_INTERVAL_SECONDS", "2")

    outbox_relay.main()

    assert producer.closed is True


def test_worker_main_recreates_producer_after_publish_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeStopEvent:
        stopped = False
        waited: list[float] = []

        def is_set(self) -> bool:
            return self.stopped

        def set(self) -> None:
            self.stopped = True

        def wait(self, delay: float) -> None:
            self.waited.append(delay)
            self.stopped = True

    class ClosableProducer:
        close_calls = 0

        def partitions_for(self, _topic: str) -> set[int]:
            return {0}

        def close(self, *, timeout: float) -> None:
            assert timeout == 5.0
            self.close_calls += 1

    stop_event = FakeStopEvent()
    producer = ClosableProducer()

    def fail_publish(*_args: Any, **_kwargs: Any) -> outbox_relay.BatchResult:
        raise RuntimeError("temporary database failure")

    monkeypatch.setattr(outbox_relay, "Event", lambda: stop_event)
    monkeypatch.setattr(outbox_relay.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(outbox_relay, "_build_producer", lambda *_args: producer)
    monkeypatch.setattr(outbox_relay, "publish_pending_batch", fail_publish)
    monkeypatch.setenv("KAFKA_DELIVERY_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv("OUTBOX_POLL_INTERVAL_SECONDS", "2")

    outbox_relay.main()

    assert producer.close_calls == 1
    assert stop_event.waited == [2.0]


def test_outbox_smoke_fails_when_event_is_not_published_before_deadline(
    outbox_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(kafka_outbox_smoke, "SessionLocal", outbox_session_factory)
    times = iter((0.0, 61.0))
    monkeypatch.setattr(kafka_outbox_smoke, "monotonic", lambda: next(times))
    monkeypatch.setattr(kafka_outbox_smoke, "sleep", lambda _seconds: None)

    with pytest.raises(SystemExit, match="n'a pas été publié"):
        kafka_outbox_smoke.verify_published_event(str(uuid4()))


def test_outbox_smoke_rejects_missing_aggregate(
    outbox_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(kafka_outbox_smoke, "SessionLocal", outbox_session_factory)

    with pytest.raises(SystemExit, match="Événement de test introuvable"):
        kafka_outbox_smoke._load_aggregate_id(uuid4())


def test_outbox_smoke_fails_when_published_message_cannot_be_found(
    outbox_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    event = add_outbox_event(outbox_session_factory)
    with outbox_session_factory() as session:
        stored = session.get(OutboxEvent, event.id)
        assert stored is not None
        stored.published_at = datetime.now(UTC)
        session.commit()

    class EmptyConsumer:
        closed = False

        def __init__(self, **_kwargs: Any) -> None:
            return None

        def subscribe(self, _topics: list[str]) -> None:
            return None

        def poll(self, **_kwargs: Any) -> dict[str, list[Any]]:
            return {}

        def close(self, *, autocommit: bool, timeout_ms: int) -> None:
            assert autocommit is False
            assert timeout_ms == 10_000
            self.closed = True

    consumer = EmptyConsumer()
    times = iter((0.0, 0.0, 0.0, 0.0, 46.0))
    monkeypatch.setattr(kafka_outbox_smoke, "SessionLocal", outbox_session_factory)
    monkeypatch.setattr(kafka_outbox_smoke, "KafkaConsumer", lambda **_kwargs: consumer)
    monkeypatch.setattr(kafka_outbox_smoke, "monotonic", lambda: next(times))
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:19092")

    with pytest.raises(SystemExit, match="aucun message correspondant"):
        kafka_outbox_smoke.verify_published_event(str(event.id))

    assert consumer.closed is True
    with outbox_session_factory() as session:
        assert session.get(OutboxEvent, event.id) is not None


def test_worker_main_waits_when_outbox_is_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeStopEvent:
        stopped = False
        delays: list[float] = []

        def is_set(self) -> bool:
            return self.stopped

        def wait(self, delay: float) -> None:
            self.delays.append(delay)
            self.stopped = True

    class ClosableProducer:
        closed = False

        def partitions_for(self, _topic: str) -> set[int]:
            return {0}

        def close(self, *, timeout: float) -> None:
            assert timeout == 30.0
            self.closed = True

    stop_event = FakeStopEvent()
    stop_event.delays = []
    producer = ClosableProducer()
    monkeypatch.setattr(outbox_relay, "Event", lambda: stop_event)
    monkeypatch.setattr(outbox_relay.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(outbox_relay, "_build_producer", lambda *_args: producer)
    monkeypatch.setattr(
        outbox_relay,
        "publish_pending_batch",
        lambda *_args, **_kwargs: outbox_relay.BatchResult(
            attempted=0,
            published=0,
            failed=False,
        ),
    )
    monkeypatch.setenv("OUTBOX_POLL_INTERVAL_SECONDS", "3")

    outbox_relay.main()

    assert stop_event.delays == [3.0]
    assert producer.closed is True


def test_outbox_smoke_cli_seed_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(sys, "argv", ["kafka_outbox_smoke", "seed"])
    monkeypatch.setattr(kafka_outbox_smoke, "seed_event", lambda: calls.append("seed"))

    kafka_outbox_smoke.main()

    assert calls == ["seed"]


def test_outbox_smoke_cli_verify_requires_event_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "argv", ["kafka_outbox_smoke", "verify"])

    with pytest.raises(SystemExit):
        kafka_outbox_smoke.main()


def test_outbox_smoke_cli_verifies_requested_event(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []
    monkeypatch.setattr(sys, "argv", ["kafka_outbox_smoke", "verify", "event-123"])
    monkeypatch.setattr(
        kafka_outbox_smoke,
        "verify_published_event",
        lambda event_id: calls.append(event_id),
    )

    kafka_outbox_smoke.main()

    assert calls == ["event-123"]
