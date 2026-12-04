"""Fabriques de producteurs et consommateurs Kafka."""

from kafka import KafkaConsumer, KafkaProducer

from app.events.config import (
    get_bootstrap_servers,
    get_consumer_group,
    get_dead_letter_topic,
    get_orders_topic,
    get_retry_topic,
)


def create_producer(*, client_id: str) -> KafkaProducer:
    """Créer un producteur durable avec idempotence activée."""
    return KafkaProducer(
        bootstrap_servers=get_bootstrap_servers(),
        client_id=client_id,
        acks="all",
        enable_idempotence=True,
        max_in_flight_requests_per_connection=5,
        request_timeout_ms=30_000,
        max_block_ms=10_000,
        linger_ms=10,
    )


def create_order_consumer() -> KafkaConsumer:
    """Créer le consumer group avec commit manuel des offsets."""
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
    )


def configured_topics() -> tuple[str, str, str]:
    """Exposer les trois topics configurés pour le flux de commandes."""
    return get_orders_topic(), get_retry_topic(), get_dead_letter_topic()
