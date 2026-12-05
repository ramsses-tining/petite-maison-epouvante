"""Fabriques de producteurs et consommateurs Kafka."""

from kafka import KafkaConsumer, KafkaProducer

from app.events.config import (
    get_bootstrap_servers,
    get_consumer_group,
    get_orders_topic,
    get_retry_topic,
    get_security_config,
)


def create_producer(
    *,
    client_id: str,
    bootstrap_servers: list[str] | None = None,
    request_timeout_ms: int = 30_000,
    max_block_ms: int = 10_000,
    linger_ms: int = 10,
    delivery_timeout_ms: int | None = None,
) -> KafkaProducer:
    """Créer un producteur durable avec idempotence et sécurité partagée."""
    options: dict[str, object] = {
        "bootstrap_servers": bootstrap_servers or get_bootstrap_servers(),
        "client_id": client_id,
        "acks": "all",
        "enable_idempotence": True,
        "max_in_flight_requests_per_connection": 5,
        "request_timeout_ms": request_timeout_ms,
        "max_block_ms": max_block_ms,
        "linger_ms": linger_ms,
    }
    if delivery_timeout_ms is not None:
        options["delivery_timeout_ms"] = delivery_timeout_ms
    options.update(get_security_config())
    return KafkaProducer(**options)


def create_order_consumer() -> KafkaConsumer:
    """Créer le consumer group avec commit manuel des offsets et sécurité partagée."""
    return KafkaConsumer(
        get_orders_topic(),
        get_retry_topic(),
        bootstrap_servers=get_bootstrap_servers(),
        client_id="pme-order-audit-consumer",
        group_id=get_consumer_group(),
        enable_auto_commit=False,
        auto_offset_reset="earliest",
        max_poll_records=1,
        session_timeout_ms=30_000,
        heartbeat_interval_ms=3_000,
        max_poll_interval_ms=300_000,
        request_timeout_ms=30_000,
        **get_security_config(),
    )
