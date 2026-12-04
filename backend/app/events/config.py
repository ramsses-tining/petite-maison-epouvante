"""Configuration Kafka partagée par les workers."""

from os import environ


def get_bootstrap_servers() -> list[str]:
    """Lire les brokers Kafka, séparés par des virgules."""
    value = environ.get("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
    servers = [item.strip() for item in value.split(",") if item.strip()]
    if not servers:
        raise ValueError("KAFKA_BOOTSTRAP_SERVERS ne contient aucun broker.")
    return servers


def get_orders_topic() -> str:
    """Retourner le topic principal des commandes."""
    return environ.get("KAFKA_TOPIC_ORDERS_CREATED", "orders.created.v1")


def get_retry_topic() -> str:
    """Retourner le topic de reprise."""
    return environ.get("KAFKA_TOPIC_ORDERS_RETRY", "orders.created.retry.v1")


def get_dead_letter_topic() -> str:
    """Retourner le topic des messages non traitables."""
    return environ.get("KAFKA_TOPIC_ORDERS_DLQ", "orders.created.dlq.v1")


def get_consumer_group() -> str:
    """Retourner le consumer group du traitement d'audit."""
    return environ.get("KAFKA_CONSUMER_GROUP", "pme-order-audit-v1")
