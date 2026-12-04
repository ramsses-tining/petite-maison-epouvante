"""Créer le topic Kafka local via l'API d'administration Kafka."""

from __future__ import annotations

import logging
import os
from time import monotonic, sleep

from kafka.admin import KafkaAdminClient
from kafka.errors import KafkaError, TopicAlreadyExistsError

LOGGER = logging.getLogger("pme.kafka_topic_init")
STARTUP_TIMEOUT_SECONDS = 60
RETRY_INTERVAL_SECONDS = 2


def main() -> None:
    """Attendre le broker puis créer les trois topics du flux de commandes."""
    bootstrap_servers = [
        item.strip()
        for item in os.environ.get("KAFKA_BOOTSTRAP_SERVERS", "kafka:19092").split(",")
        if item.strip()
    ]
    topics = {
        os.environ.get("KAFKA_TOPIC_ORDERS_CREATED", "orders.created.v1"),
        os.environ.get("KAFKA_TOPIC_ORDERS_RETRY", "orders.created.retry.v1"),
        os.environ.get("KAFKA_TOPIC_ORDERS_DLQ", "orders.created.dlq.v1"),
    }
    deadline = monotonic() + STARTUP_TIMEOUT_SECONDS

    while True:
        admin: KafkaAdminClient | None = None
        try:
            admin = KafkaAdminClient(
                bootstrap_servers=bootstrap_servers,
                client_id="pme-kafka-topic-init",
                bootstrap_timeout_ms=5_000,
                request_timeout_ms=5_000,
            )
            existing_topics = set(admin.list_topics())
            missing_topics = {
                name: {
                    "num_partitions": 3,
                    "replication_factor": 1,
                    "configs": {
                        "min.insync.replicas": "1",
                        "retention.ms": "604800000",
                    },
                }
                for name in sorted(topics - existing_topics)
            }
            if missing_topics:
                try:
                    admin.create_topics(
                        missing_topics,
                        timeout_ms=15_000,
                        wait_for_metadata=True,
                    )
                except TopicAlreadyExistsError:
                    # Une autre instance a pu créer un topic entre list_topics
                    # et create_topics ; la boucle revalide l'ensemble.
                    pass

            current_topics = set(admin.list_topics())
            if topics.issubset(current_topics):
                LOGGER.info("Topics Kafka prêts : %s", ", ".join(sorted(topics)))
                return
            raise KafkaError("Tous les topics Kafka ne sont pas encore disponibles.")
        except KafkaError as exc:
            if monotonic() >= deadline:
                raise RuntimeError(
                    f"Kafka indisponible après {STARTUP_TIMEOUT_SECONDS} secondes."
                ) from exc
            LOGGER.info(
                "Broker/topics Kafka pas encore prêts ; nouvelle tentative dans %s s.",
                RETRY_INTERVAL_SECONDS,
            )
            sleep(RETRY_INTERVAL_SECONDS)
        finally:
            if admin is not None:
                admin.close()


if __name__ == "__main__":
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    main()
