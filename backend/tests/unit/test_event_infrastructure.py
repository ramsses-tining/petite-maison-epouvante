"""Tests ciblés pour couvrir les contrats et fabriques Kafka."""

import json
import shutil
import ssl
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from app.events import config, kafka_client, metrics, retry_policy
from app.events.contracts import parse_order_created_event


def build_event() -> dict[str, object]:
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


def encode_event(event: object) -> bytes:
    return json.dumps(event).encode("utf-8")


def test_kafka_configuration_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("KAFKA_BOOTSTRAP_SERVERS", raising=False)
    monkeypatch.delenv("KAFKA_TOPIC_ORDERS_CREATED", raising=False)
    monkeypatch.delenv("KAFKA_TOPIC_ORDERS_RETRY", raising=False)
    monkeypatch.delenv("KAFKA_TOPIC_ORDERS_DLQ", raising=False)
    monkeypatch.delenv("KAFKA_CONSUMER_GROUP", raising=False)
    monkeypatch.delenv("KAFKA_SECURITY_PROTOCOL", raising=False)
    monkeypatch.delenv("KAFKA_SASL_MECHANISM", raising=False)
    monkeypatch.delenv("KAFKA_SASL_USERNAME", raising=False)
    monkeypatch.delenv("KAFKA_SASL_PASSWORD", raising=False)
    monkeypatch.delenv("KAFKA_SASL_CREDENTIALS_FILE", raising=False)
    monkeypatch.delenv("KAFKA_SSL_CA_FILE", raising=False)

    assert config.get_bootstrap_servers() == ["localhost:9092"]
    assert config.get_security_config() == {"security_protocol": "PLAINTEXT"}
    assert config.get_orders_topic() == "orders.created.v1"
    assert config.get_retry_topic() == "orders.created.retry.v1"
    assert config.get_dead_letter_topic() == "orders.created.dlq.v1"
    assert config.get_consumer_group() == "pme-order-audit-v1"


def test_kafka_configuration_reads_and_normalizes_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", " kafka-1:9092, ,kafka-2:9092 ")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_CREATED", "orders.custom.v2")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_RETRY", "orders.retry.custom.v2")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_DLQ", "orders.dlq.custom.v2")
    monkeypatch.setenv("KAFKA_CONSUMER_GROUP", "audit-custom")

    assert config.get_bootstrap_servers() == ["kafka-1:9092", "kafka-2:9092"]
    assert config.get_orders_topic() == "orders.custom.v2"
    assert config.get_retry_topic() == "orders.retry.custom.v2"
    assert config.get_dead_letter_topic() == "orders.dlq.custom.v2"
    assert config.get_consumer_group() == "audit-custom"


@pytest.mark.parametrize("value", ["", " ", " , , "])
def test_kafka_configuration_rejects_empty_broker_list(
    monkeypatch: pytest.MonkeyPatch,
    value: str,
) -> None:
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", value)

    with pytest.raises(ValueError, match="aucun broker"):
        config.get_bootstrap_servers()


def test_kafka_producer_factory_uses_durable_idempotent_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeProducer:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    monkeypatch.setattr(kafka_client, "KafkaProducer", FakeProducer)
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka-a:19092,kafka-b:19092")

    producer = kafka_client.create_producer(client_id="pme-test-producer")

    assert isinstance(producer, FakeProducer)
    assert captured["bootstrap_servers"] == ["kafka-a:19092", "kafka-b:19092"]
    assert captured["client_id"] == "pme-test-producer"
    assert captured["acks"] == "all"
    assert captured["enable_idempotence"] is True
    assert captured["max_in_flight_requests_per_connection"] == 5
    assert captured["request_timeout_ms"] == 30_000
    assert captured["max_block_ms"] == 10_000
    assert captured["linger_ms"] == 10
    assert captured["security_protocol"] == "PLAINTEXT"


def test_kafka_consumer_factory_uses_manual_commit_and_expected_topics(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, object] = {}

    class FakeConsumer:
        def __init__(self, *topics: str, **kwargs: object) -> None:
            captured["topics"] = topics
            captured.update(kwargs)

    monkeypatch.setattr(kafka_client, "KafkaConsumer", FakeConsumer)
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:19092")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_CREATED", "orders.v2")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_RETRY", "orders.retry.v2")
    monkeypatch.setenv("KAFKA_CONSUMER_GROUP", "audit-v2")

    consumer = kafka_client.create_order_consumer()

    assert isinstance(consumer, FakeConsumer)
    assert captured["topics"] == ("orders.v2", "orders.retry.v2")
    assert captured["bootstrap_servers"] == ["kafka:19092"]
    assert captured["client_id"] == "pme-order-audit-consumer"
    assert captured["group_id"] == "audit-v2"
    assert captured["enable_auto_commit"] is False
    assert captured["auto_offset_reset"] == "earliest"
    assert captured["max_poll_records"] == 1
    assert captured["session_timeout_ms"] == 30_000
    assert captured["heartbeat_interval_ms"] == 3_000
    assert captured["max_poll_interval_ms"] == 300_000
    assert captured["security_protocol"] == "PLAINTEXT"


def configure_sasl_ssl_environment(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> tuple[Path, Path]:
    """Préparer un certificat CA système et un fichier de mot de passe temporaire."""
    ca_bundle = ssl.get_default_verify_paths().cafile
    if not ca_bundle or not Path(ca_bundle).is_file():
        pytest.skip("Aucun bundle de certificats système disponible pour ce test.")
    ca_file = tmp_path / "ca.crt"
    shutil.copyfile(ca_bundle, ca_file)
    password_file = tmp_path / "password"
    password_file.write_text("test-password-not-for-production\n", encoding="utf-8")
    monkeypatch.setenv("KAFKA_SECURITY_PROTOCOL", "SASL_SSL")
    monkeypatch.setenv("KAFKA_SASL_MECHANISM", "SCRAM-SHA-512")
    monkeypatch.setenv("KAFKA_SASL_USERNAME", "pme-outbox-relay")
    monkeypatch.setenv("KAFKA_SASL_CREDENTIALS_FILE", str(password_file))
    monkeypatch.setenv("KAFKA_SSL_CA_FILE", str(ca_file))
    monkeypatch.delenv("KAFKA_SASL_PASSWORD", raising=False)
    return ca_file, password_file


def test_sasl_ssl_reads_password_from_file_and_keeps_hostname_verification(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ca_file, password_file = configure_sasl_ssl_environment(monkeypatch, tmp_path)

    options = config.get_security_config()

    assert options == {
        "security_protocol": "SASL_SSL",
        "sasl_mechanism": "SCRAM-SHA-512",
        "sasl_plain_username": "pme-outbox-relay",
        "sasl_plain_password": "test-password-not-for-production",
        "ssl_cafile": str(ca_file),
        "ssl_check_hostname": True,
    }
    assert password_file.read_text(encoding="utf-8").endswith("\n")


def test_sasl_ssl_rejects_password_environment_variable(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    configure_sasl_ssl_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("KAFKA_SASL_PASSWORD", "must-not-be-read")

    with pytest.raises(ValueError, match="KAFKA_SASL_CREDENTIALS_FILE"):
        config.get_security_config()


def test_sasl_ssl_requires_password_file_and_non_empty_password(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ca_file, password_file = configure_sasl_ssl_environment(monkeypatch, tmp_path)
    monkeypatch.setenv("KAFKA_SASL_CREDENTIALS_FILE", str(tmp_path / "missing-password"))

    with pytest.raises(ValueError, match="absent ou illisible"):
        config.get_security_config()

    password_file.write_bytes(b"\r\n")
    monkeypatch.setenv("KAFKA_SASL_CREDENTIALS_FILE", str(password_file))
    monkeypatch.setenv("KAFKA_SSL_CA_FILE", str(ca_file))
    with pytest.raises(ValueError, match="est vide"):
        config.get_security_config()


def test_sasl_ssl_requires_username_and_valid_ca(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    ca_file, _password_file = configure_sasl_ssl_environment(monkeypatch, tmp_path)
    monkeypatch.delenv("KAFKA_SASL_USERNAME")
    with pytest.raises(ValueError, match="KAFKA_SASL_USERNAME"):
        config.get_security_config()

    monkeypatch.setenv("KAFKA_SASL_USERNAME", "pme-outbox-relay")
    invalid_ca = tmp_path / "invalid-ca.crt"
    invalid_ca.write_text("not a certificate", encoding="utf-8")
    monkeypatch.setenv("KAFKA_SSL_CA_FILE", str(invalid_ca))
    with pytest.raises(ValueError, match="certificat CA Kafka"):
        config.get_security_config()
    assert ca_file.is_file()


@pytest.mark.parametrize(
    ("variable", "value", "message"),
    [
        ("KAFKA_SECURITY_PROTOCOL", "SASL_PLAINTEXT", "PLAINTEXT ou SASL_SSL"),
        ("KAFKA_SECURITY_PROTOCOL", "SSL", "PLAINTEXT ou SASL_SSL"),
        ("KAFKA_SASL_MECHANISM", "PLAIN", "SCRAM-SHA-512"),
    ],
)
def test_sasl_ssl_rejects_unapproved_protocols_and_mechanisms(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    variable: str,
    value: str,
    message: str,
) -> None:
    configure_sasl_ssl_environment(monkeypatch, tmp_path)
    monkeypatch.setenv(variable, value)
    with pytest.raises(ValueError, match=message):
        config.get_security_config()


def test_producer_factory_applies_sasl_ssl_options(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}

    class FakeProducer:
        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    configure_sasl_ssl_environment(monkeypatch, tmp_path)
    monkeypatch.setattr(kafka_client, "KafkaProducer", FakeProducer)
    producer = kafka_client.create_producer(
        client_id="pme-test-sasl-producer",
        bootstrap_servers=["pme-kafka-kafka-bootstrap.pme-messaging.svc.cluster.local:9093"],
    )

    assert isinstance(producer, FakeProducer)
    assert captured["security_protocol"] == "SASL_SSL"
    assert captured["sasl_mechanism"] == "SCRAM-SHA-512"
    assert captured["sasl_plain_username"] == "pme-outbox-relay"
    assert captured["sasl_plain_password"] == "test-password-not-for-production"
    assert captured["ssl_check_hostname"] is True
    assert captured["bootstrap_servers"] == [
        "pme-kafka-kafka-bootstrap.pme-messaging.svc.cluster.local:9093"
    ]


def test_consumer_factory_applies_sasl_ssl_options(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    captured: dict[str, object] = {}

    class FakeConsumer:
        def __init__(self, *topics: str, **kwargs: object) -> None:
            captured["topics"] = topics
            captured.update(kwargs)

    configure_sasl_ssl_environment(monkeypatch, tmp_path)
    monkeypatch.setattr(kafka_client, "KafkaConsumer", FakeConsumer)
    consumer = kafka_client.create_order_consumer()

    assert isinstance(consumer, FakeConsumer)
    assert captured["security_protocol"] == "SASL_SSL"
    assert captured["sasl_mechanism"] == "SCRAM-SHA-512"
    assert captured["sasl_plain_username"] == "pme-outbox-relay"
    assert captured["ssl_check_hostname"] is True


@pytest.mark.parametrize(
    "raw_value",
    [
        b"not-json",
        b"\xff",
    ],
)
def test_event_contract_rejects_invalid_json_and_utf8(raw_value: bytes) -> None:
    with pytest.raises(ValueError, match="JSON UTF-8"):
        parse_order_created_event(raw_value)


@pytest.mark.parametrize("raw_value", [b"null", b"[]", b'"text"', b"42"])
def test_event_contract_requires_a_json_object(raw_value: bytes) -> None:
    with pytest.raises(ValueError, match="objet JSON"):
        parse_order_created_event(raw_value)


def test_event_contract_reports_missing_envelope_fields() -> None:
    with pytest.raises(ValueError, match="Champs d'enveloppe manquants"):
        parse_order_created_event(b'{"event_type":"order.created"}')


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("event_id", "not-a-uuid"),
        ("aggregate_id", "not-a-uuid"),
        ("occurred_at", "not-a-date"),
    ],
)
def test_event_contract_rejects_invalid_identifiers_and_dates(
    field: str,
    value: str,
) -> None:
    event = build_event()
    event[field] = value

    with pytest.raises(ValueError, match="Identifiant ou date"):
        parse_order_created_event(encode_event(event))


def test_event_contract_requires_timezone_aware_timestamp() -> None:
    event = build_event()
    event["occurred_at"] = "2026-12-04T12:00:00"

    with pytest.raises(ValueError, match="fuseau horaire"):
        parse_order_created_event(encode_event(event))


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("event_type", "order.updated", "Type d'événement"),
        ("schema_version", "1", "schema_version doit être un entier"),
        ("schema_version", True, "schema_version doit être un entier"),
        ("schema_version", 2, "Version de schéma"),
        ("aggregate_type", "customer", "aggregate_type"),
    ],
)
def test_event_contract_validates_envelope_semantics(
    field: str,
    value: object,
    message: str,
) -> None:
    event = build_event()
    event[field] = value

    with pytest.raises(ValueError, match=message):
        parse_order_created_event(encode_event(event))


def test_event_contract_requires_object_payload() -> None:
    event = build_event()
    event["payload"] = []

    with pytest.raises(ValueError, match="payload de commande"):
        parse_order_created_event(encode_event(event))


@pytest.mark.parametrize(
    "field",
    ["order_id", "store_id", "status", "total_amount", "currency", "item_count"],
)
def test_event_contract_requires_all_order_payload_fields(field: str) -> None:
    event = build_event()
    del event["payload"][field]  # type: ignore[index]

    with pytest.raises(ValueError, match="Champ de payload manquant"):
        parse_order_created_event(encode_event(event))


@pytest.mark.parametrize("item_count", [0, -1, True, "1"])
def test_event_contract_requires_positive_integer_item_count(
    item_count: object,
) -> None:
    event = build_event()
    event["payload"]["item_count"] = item_count  # type: ignore[index]

    with pytest.raises(ValueError, match="item_count"):
        parse_order_created_event(encode_event(event))


def test_event_contract_normalizes_timestamp_to_utc() -> None:
    event = build_event()
    event["occurred_at"] = "2026-12-04T14:00:00+02:00"

    parsed = parse_order_created_event(encode_event(event))

    assert parsed["occurred_at"].tzinfo == UTC
    assert parsed["occurred_at"] == datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def test_consumer_retry_policy_rejects_non_positive_attempt() -> None:
    with pytest.raises(ValueError, match="doit être positif"):
        retry_policy.consumer_retry_delay_seconds(0)


def test_consumer_metrics_register_expected_prometheus_metrics() -> None:
    assert metrics.ORDER_EVENTS_PROCESSED._name == "pme_order_events_processed"
    assert metrics.ORDER_EVENTS_DUPLICATED._name == "pme_order_events_duplicated"
    assert metrics.ORDER_EVENTS_RETRIED._name == "pme_order_events_retried"
    assert metrics.ORDER_EVENTS_DEAD_LETTERED._name == "pme_order_events_dead_lettered"
    assert metrics.ORDER_EVENTS_CONSUMER_LAG._name == "pme_order_events_consumer_lag"
    assert metrics.ORDER_EVENTS_CONSUMER_LAG._labelnames == ("topic", "partition")


def test_event_contract_rejects_order_id_not_matching_aggregate() -> None:
    event = build_event()
    event["payload"]["order_id"] = str(uuid4())  # type: ignore[index]

    with pytest.raises(ValueError, match="ne correspond pas"):
        parse_order_created_event(encode_event(event))
