"""Tests des chemins de reprise, d'idempotence et d'arrêt du consumer Kafka."""

import json
from collections.abc import Generator
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest
from kafka import TopicPartition
from kafka.errors import KafkaError
from prometheus_client import generate_latest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.events import order_audit_consumer as worker
from app.events.contracts import parse_order_created_event
from app.models.order_event_audit import OrderEventAudit


class NullHealthServer:
    def shutdown(self) -> None:
        pass

    def server_close(self) -> None:
        pass


@pytest.fixture(autouse=True)
def disable_http_worker_health_server(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        worker,
        "start_worker_health_server",
        lambda *_args, **_kwargs: NullHealthServer(),
    )


class CompletedFuture:
    def get(self, timeout: int | None = None) -> str:
        return "ack"


class RecordingProducer:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []
        self.flushed = False
        self.closed = False

    def send(self, topic: str, **kwargs: Any) -> CompletedFuture:
        self.records.append({"topic": topic, **kwargs})
        return CompletedFuture()

    def flush(self, timeout: float | None = None) -> None:
        self.flushed = True

    def close(self, timeout: float | None = None) -> None:
        self.closed = True

    def partitions_for(self, _topic: str) -> set[int]:
        return {0}


class FakeStopEvent:
    def __init__(self, *, stop_on_wait: bool = False) -> None:
        self.stopped = False
        self.stop_on_wait = stop_on_wait
        self.waited: list[float] = []

    def clear(self) -> None:
        self.stopped = False

    def is_set(self) -> bool:
        return self.stopped

    def set(self) -> None:
        self.stopped = True

    def wait(self, timeout: float | None = None) -> bool:
        self.waited.append(timeout or 0.0)
        if self.stop_on_wait:
            self.stopped = True
        return self.stopped


@pytest.fixture
def session_factory() -> Generator[sessionmaker[Session], None, None]:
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


def build_envelope() -> dict[str, Any]:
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


def make_record(
    *,
    value: bytes = b"not-json",
    headers: list[tuple[str, bytes]] | None = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        topic="orders.created.v1",
        partition=0,
        offset=7,
        key=b"order-1",
        value=value,
        headers=headers,
        leader_epoch=3,
    )


def test_header_helpers_read_and_replace_without_losing_other_headers() -> None:
    headers = [("trace-id", b"abc"), ("x-retry-attempt", b"1")]

    assert worker.header_value(headers, "trace-id") == b"abc"
    assert worker.header_value(headers, "missing") is None
    assert worker.header_value(None, "trace-id") is None
    assert worker.replace_header(headers, "x-retry-attempt", b"2") == [
        ("trace-id", b"abc"),
        ("x-retry-attempt", b"2"),
    ]
    assert worker.replace_header(None, "new-header", b"value") == [("new-header", b"value")]


def test_retry_attempt_accepts_missing_and_valid_headers() -> None:
    assert worker.retry_attempt(None) == 0
    assert worker.retry_attempt([]) == 0
    assert worker.retry_attempt([("x-retry-attempt", b"3")]) == 3


@pytest.mark.parametrize("value", [b"\xff", b"not-a-number", b"-1"])
def test_retry_attempt_rejects_malformed_headers(value: bytes) -> None:
    with pytest.raises(ValueError):
        worker.retry_attempt([("x-retry-attempt", value)])


def test_wait_for_retry_window_uses_delay_and_caps_maximum(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop_event = FakeStopEvent()
    monkeypatch.setattr(worker, "STOP_EVENT", stop_event)
    monkeypatch.setattr(worker.time, "time", lambda: 1_000.0)

    worker.wait_for_retry_window(None)
    worker.wait_for_retry_window([("x-retry-after-ms", b"1025000")])
    worker.wait_for_retry_window([("x-retry-after-ms", b"999000")])
    worker.wait_for_retry_window([("x-retry-after-ms", b"999999999")])

    assert stop_event.waited == [25.0, 0.0, 60.0]


@pytest.mark.parametrize("value", [b"\xff", b"not-a-timestamp"])
def test_wait_for_retry_window_rejects_malformed_timestamp(
    monkeypatch: pytest.MonkeyPatch,
    value: bytes,
) -> None:
    monkeypatch.setattr(worker, "STOP_EVENT", FakeStopEvent())

    with pytest.raises(ValueError, match="x-retry-after-ms"):
        worker.wait_for_retry_window([("x-retry-after-ms", value)])


def test_publish_retry_replaces_retry_headers_and_waits_for_ack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(worker.time, "time", lambda: 1_000.0)
    producer = RecordingProducer()
    record = make_record(
        value=b'{"event_id":"one"}',
        headers=[
            ("trace-id", b"abc"),
            ("x-retry-attempt", b"8"),
            ("x-retry-after-ms", b"old"),
        ],
    )

    worker.publish_retry(producer, record, attempt=2)

    sent = producer.records[0]
    assert sent["topic"] == "orders.created.retry.v1"
    assert sent["key"] == record.key
    assert sent["value"] == record.value
    assert sent["headers"] == [
        ("trace-id", b"abc"),
        ("x-retry-attempt", b"2"),
        ("x-retry-after-ms", b"1002000"),
    ]


def test_publish_dead_letter_adds_reason_timestamp_and_source_topic() -> None:
    producer = RecordingProducer()
    record = make_record(
        headers=[
            ("trace-id", b"abc"),
            ("x-source-topic", b"old-topic"),
        ]
    )

    worker.publish_dead_letter(producer, record, reason="x" * 600)

    sent = producer.records[0]
    headers = dict(sent["headers"])
    assert sent["topic"] == "orders.created.dlq.v1"
    assert sent["key"] == record.key
    assert sent["value"] == record.value
    assert headers["trace-id"] == b"abc"
    assert len(headers["x-dead-letter-reason"]) == 500
    assert b"T" in headers["x-dead-lettered-at"]
    assert headers["x-source-topic"] == b"orders.created.v1"


def test_persist_order_event_treats_concurrent_primary_key_conflict_as_duplicate() -> None:
    class FakeSession:
        def __enter__(self) -> "FakeSession":
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def get(self, *_args: object) -> None:
            return None

        def add(self, _event: OrderEventAudit) -> None:
            return None

        def flush(self) -> None:
            raise IntegrityError("insert", {}, RuntimeError("duplicate key"))

    class FakeFactory:
        def begin(self) -> FakeSession:
            return FakeSession()

    envelope = build_envelope()
    parsed = parse_order_created_event(json.dumps(envelope).encode("utf-8"))

    assert worker.persist_order_event(FakeFactory(), parsed) is False  # type: ignore[arg-type]


def test_handle_record_processes_and_deduplicates_a_valid_event(
    session_factory: sessionmaker[Session],
) -> None:
    envelope = build_envelope()
    record = make_record(value=json.dumps(envelope).encode("utf-8"))
    producer = RecordingProducer()

    assert worker.handle_record(record, session_factory, producer) == "processed"
    assert worker.handle_record(record, session_factory, producer) == "duplicated"
    assert producer.records == []


def test_handle_record_sends_exhausted_database_retries_to_dlq(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    envelope = build_envelope()
    record = make_record(
        value=json.dumps(envelope).encode("utf-8"),
        headers=[("x-retry-attempt", str(worker.MAX_RETRIES).encode("ascii"))],
    )
    producer = RecordingProducer()

    def fail_persist(_factory: object, _envelope: object) -> bool:
        raise SQLAlchemyError("database still unavailable")

    monkeypatch.setattr(worker, "persist_order_event", fail_persist)

    assert worker.handle_record(record, sessionmaker(), producer) == "dead_lettered"
    assert producer.records[0]["topic"] == "orders.created.dlq.v1"


def test_commit_record_commits_only_the_next_offset() -> None:
    captured: dict[str, object] = {}

    class FakeConsumer:
        def commit(self, *, offsets: dict[TopicPartition, Any]) -> None:
            captured.update(offsets)

    record = make_record()
    worker.commit_record(FakeConsumer(), record)  # type: ignore[arg-type]

    key = TopicPartition(record.topic, record.partition)
    assert captured[key].offset == record.offset + 1
    assert captured[key].metadata == ""
    assert captured[key].leader_epoch == record.leader_epoch


def test_update_consumer_lag_handles_empty_assignment_and_updates_gauge() -> None:
    partition = TopicPartition("orders.created.v1", 42)

    class FakeConsumer:
        def __init__(self, assigned: set[TopicPartition]) -> None:
            self.assigned = assigned

        def assignment(self) -> set[TopicPartition]:
            return self.assigned

        def end_offsets(self, _partitions: set[TopicPartition]) -> dict[TopicPartition, int]:
            return {partition: 10}

        def position(self, _partition: TopicPartition) -> int:
            return 6

    worker.update_consumer_lag(FakeConsumer(set()))  # type: ignore[arg-type]
    worker.update_consumer_lag(FakeConsumer({partition}))  # type: ignore[arg-type]

    payload = generate_latest().decode("utf-8")
    assert 'pme_order_events_consumer_lag{partition="42",topic="orders.created.v1"} 4.0' in payload


def test_update_consumer_lag_swallows_kafka_metadata_errors() -> None:
    partition = TopicPartition("orders.created.v1", 0)

    class FakeConsumer:
        def assignment(self) -> set[TopicPartition]:
            return {partition}

        def end_offsets(self, _partitions: set[TopicPartition]) -> dict[TopicPartition, int]:
            raise KafkaError("metadata unavailable")

    worker.update_consumer_lag(FakeConsumer())  # type: ignore[arg-type]


def test_request_shutdown_sets_stop_event(monkeypatch: pytest.MonkeyPatch) -> None:
    stop_event = FakeStopEvent()
    monkeypatch.setattr(worker, "STOP_EVENT", stop_event)

    worker.request_shutdown(15, None)

    assert stop_event.is_set()


def test_main_consumes_record_commits_offset_and_closes_clients(
    monkeypatch: pytest.MonkeyPatch,
    session_factory: sessionmaker[Session],
) -> None:
    stop_event = FakeStopEvent()
    producer = RecordingProducer()
    record = make_record(value=b"valid-event")
    committed: list[dict[TopicPartition, Any]] = []

    class FakeConsumer:
        def poll(self, *, timeout_ms: int, max_records: int) -> dict[str, list[Any]]:
            assert timeout_ms == 1_000
            assert max_records == 1
            return {"orders.created.v1": [record]}

        def commit(self, *, offsets: dict[TopicPartition, Any]) -> None:
            committed.append(offsets)

        def assignment(self) -> set[TopicPartition]:
            return {TopicPartition("orders.created.v1", 0)}

        def end_offsets(self, partitions: set[TopicPartition]) -> dict[TopicPartition, int]:
            return {partition: 1 for partition in partitions}

        def position(self, _partition: TopicPartition) -> int:
            return 1

        def close(self) -> None:
            self.closed = True

    consumer = FakeConsumer()
    consumer.closed = False

    def process_record(*_args: object) -> str:
        stop_event.set()
        return "processed"

    monkeypatch.setattr(worker, "STOP_EVENT", stop_event)
    monkeypatch.setattr(worker.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(worker, "start_http_server", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "create_order_consumer", lambda: consumer)
    monkeypatch.setattr(
        worker,
        "create_producer",
        lambda **_kwargs: producer,
    )
    monkeypatch.setattr(worker, "handle_record", process_record)
    monkeypatch.setattr(worker, "SessionLocal", session_factory)

    worker.main()

    assert len(committed) == 1
    assert consumer.closed is True
    assert producer.flushed is True
    assert producer.closed is True


def test_main_routes_invalid_retry_window_to_dlq_and_commits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop_event = FakeStopEvent()
    producer = RecordingProducer()
    record = make_record(headers=[("x-retry-after-ms", b"not-a-time")])
    committed: list[dict[TopicPartition, Any]] = []

    class FakeConsumer:
        def poll(self, **_kwargs: object) -> dict[str, list[Any]]:
            return {"orders.created.v1": [record]}

        def commit(self, *, offsets: dict[TopicPartition, Any]) -> None:
            committed.append(offsets)
            stop_event.set()

        def assignment(self) -> set[TopicPartition]:
            return set()

        def close(self) -> None:
            self.closed = True

    consumer = FakeConsumer()
    consumer.closed = False
    monkeypatch.setattr(worker, "STOP_EVENT", stop_event)
    monkeypatch.setattr(worker.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(worker, "start_http_server", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "create_order_consumer", lambda: consumer)
    monkeypatch.setattr(worker, "create_producer", lambda **_kwargs: producer)

    worker.main()

    assert len(producer.records) == 1
    assert producer.records[0]["topic"] == "orders.created.dlq.v1"
    assert len(committed) == 1
    assert consumer.closed is True
    assert producer.closed is True


def test_main_handles_kafka_errors_and_stops_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop_event = FakeStopEvent(stop_on_wait=True)
    producer = RecordingProducer()

    class FakeConsumer:
        def poll(self, **_kwargs: object) -> dict[str, list[Any]]:
            raise KafkaError("broker unavailable")

        def close(self) -> None:
            self.closed = True

    consumer = FakeConsumer()
    consumer.closed = False
    monkeypatch.setattr(worker, "STOP_EVENT", stop_event)
    monkeypatch.setattr(worker.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(worker, "start_http_server", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(worker, "create_order_consumer", lambda: consumer)
    monkeypatch.setattr(worker, "create_producer", lambda **_kwargs: producer)

    worker.main()

    assert stop_event.waited == [1.0]
    assert consumer.closed is True
    assert producer.flushed is True
    assert producer.closed is True
