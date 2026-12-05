"""Consommateur Kafka idempotent des événements order.created."""

import logging
import signal
import threading
import time
from datetime import UTC, datetime
from typing import Any

from kafka import KafkaConsumer, KafkaProducer, OffsetAndMetadata, TopicPartition
from kafka.errors import KafkaError
from prometheus_client import start_http_server
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.db.session import SessionLocal
from app.events.config import get_dead_letter_topic, get_retry_topic
from app.events.contracts import parse_order_created_event
from app.events.kafka_client import create_order_consumer, create_producer
from app.events.metrics import (
    ORDER_EVENTS_CONSUMER_LAG,
    ORDER_EVENTS_DEAD_LETTERED,
    ORDER_EVENTS_DUPLICATED,
    ORDER_EVENTS_PROCESSED,
    ORDER_EVENTS_RETRIED,
)
from app.events.retry_policy import consumer_retry_delay_seconds
from app.health import WorkerHealth, start_worker_health_server
from app.models.order_event_audit import OrderEventAudit

LOGGER = logging.getLogger("pme.order_audit_consumer")
STOP_EVENT = threading.Event()
MAX_RETRIES = 5
PRODUCER_ACK_TIMEOUT_SECONDS = 30
MAX_RETRY_WAIT_SECONDS = 60
HEALTH_CHECK_INTERVAL_SECONDS = 15
WORKER_HEALTH: WorkerHealth | None = None


def persist_order_event(
    session_factory: sessionmaker,
    envelope: dict[str, Any],
) -> bool:
    """Persister un événement ; la clé primaire event_id rend le traitement idempotent."""
    event = OrderEventAudit(
        event_id=envelope["event_id"],
        event_type=envelope["event_type"],
        schema_version=envelope["schema_version"],
        aggregate_type=envelope["aggregate_type"],
        aggregate_id=envelope["aggregate_id"],
        occurred_at=envelope["occurred_at"],
        payload=envelope["payload"],
    )

    try:
        with session_factory.begin() as session:
            if session.get(OrderEventAudit, event.event_id) is not None:
                return False
            session.add(event)
            session.flush()
    except IntegrityError:
        # Deux consommateurs concurrents peuvent tenter le même event_id.
        # La contrainte PK arbitre la course sans dupliquer l'effet durable.
        return False

    return True


def header_value(headers: list[tuple[str, bytes]] | None, name: str) -> bytes | None:
    """Lire la valeur d'un header Kafka sans afficher le contenu du message."""
    for header_name, value in headers or []:
        if header_name == name:
            return value
    return None


def replace_header(
    headers: list[tuple[str, bytes]] | None,
    name: str,
    value: bytes,
) -> list[tuple[str, bytes]]:
    """Remplacer un header technique en conservant les autres headers."""
    retained = [(key, item) for key, item in headers or [] if key != name]
    retained.append((name, value))
    return retained


def retry_attempt(headers: list[tuple[str, bytes]] | None) -> int:
    """Lire le compteur de retry d'un message, ou zéro pour le topic principal."""
    value = header_value(headers, "x-retry-attempt")
    if value is None:
        return 0
    try:
        attempt = int(value.decode("ascii"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Le header x-retry-attempt est invalide.") from exc
    if attempt < 0:
        raise ValueError("Le header x-retry-attempt doit être positif ou nul.")
    return attempt


def wait_for_retry_window(headers: list[tuple[str, bytes]] | None) -> None:
    """Respecter le délai de reprise, sans laisser un header provoquer une attente infinie."""
    value = header_value(headers, "x-retry-after-ms")
    if value is None:
        return
    try:
        retry_at_ms = int(value.decode("ascii"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("Le header x-retry-after-ms est invalide.") from exc
    delay = max(0.0, (retry_at_ms - int(time.time() * 1000)) / 1000)
    STOP_EVENT.wait(min(delay, MAX_RETRY_WAIT_SECONDS))


def publish_retry(
    producer: KafkaProducer,
    record: Any,
    *,
    attempt: int,
) -> None:
    """Publier un retry et attendre son accusé avant le commit de l'offset source."""
    delay = consumer_retry_delay_seconds(attempt)
    headers = replace_header(record.headers, "x-retry-attempt", str(attempt).encode("ascii"))
    headers = replace_header(
        headers,
        "x-retry-after-ms",
        str(int((time.time() + delay) * 1000)).encode("ascii"),
    )
    producer.send(
        get_retry_topic(),
        key=record.key,
        value=record.value,
        headers=headers,
    ).get(timeout=PRODUCER_ACK_TIMEOUT_SECONDS)
    ORDER_EVENTS_RETRIED.inc()


def publish_dead_letter(
    producer: KafkaProducer,
    record: Any,
    *,
    reason: str,
) -> None:
    """Publier un message non traitable dans la DLQ avant de valider son offset."""
    headers = replace_header(
        record.headers,
        "x-dead-letter-reason",
        reason[:500].encode("utf-8", errors="replace"),
    )
    headers = replace_header(
        headers,
        "x-dead-lettered-at",
        datetime.now(UTC).isoformat().encode("ascii"),
    )
    headers = replace_header(headers, "x-source-topic", record.topic.encode("utf-8"))
    producer.send(
        get_dead_letter_topic(),
        key=record.key,
        value=record.value,
        headers=headers,
    ).get(timeout=PRODUCER_ACK_TIMEOUT_SECONDS)
    ORDER_EVENTS_DEAD_LETTERED.inc()


def handle_record(
    record: Any,
    session_factory: sessionmaker,
    producer: KafkaProducer,
) -> str:
    """Traiter un message, le retenter ou l'envoyer en DLQ avant tout commit."""
    try:
        envelope = parse_order_created_event(record.value)
        attempt = retry_attempt(record.headers)
    except ValueError as exc:
        publish_dead_letter(producer, record, reason=str(exc))
        return "dead_lettered"

    try:
        created = persist_order_event(session_factory, envelope)
    except SQLAlchemyError as exc:
        if attempt < MAX_RETRIES:
            publish_retry(producer, record, attempt=attempt + 1)
            LOGGER.warning(
                "Échec transitoire du traitement event_id=%s attempt=%s error=%s",
                envelope["event_id"],
                attempt + 1,
                type(exc).__name__,
            )
            return "retried"
        publish_dead_letter(
            producer,
            record,
            reason=f"Nombre maximal de reprises atteint : {type(exc).__name__}",
        )
        return "dead_lettered"

    if created:
        ORDER_EVENTS_PROCESSED.inc()
        LOGGER.info("Événement de commande audité event_id=%s", envelope["event_id"])
        return "processed"

    ORDER_EVENTS_DUPLICATED.inc()
    LOGGER.info("Événement déjà traité event_id=%s", envelope["event_id"])
    return "duplicated"


def commit_record(consumer: KafkaConsumer, record: Any) -> None:
    """Valider uniquement l'offset du message dont le traitement est terminé."""
    topic_partition = TopicPartition(record.topic, record.partition)
    consumer.commit(
        offsets={
            topic_partition: OffsetAndMetadata(
                record.offset + 1,
                "",
                getattr(record, "leader_epoch", -1),
            )
        }
    )


def update_consumer_lag(consumer: KafkaConsumer) -> None:
    """Mettre à jour le retard estimé sur chaque partition affectée."""
    partitions = consumer.assignment()
    if not partitions:
        return
    try:
        end_offsets = consumer.end_offsets(partitions)
        for partition in partitions:
            position = consumer.position(partition)
            lag = max(0, end_offsets.get(partition, 0) - (position or 0))
            ORDER_EVENTS_CONSUMER_LAG.labels(
                topic=partition.topic,
                partition=str(partition.partition),
            ).set(lag)
    except KafkaError:
        LOGGER.debug("Impossible de calculer le retard du consumer group.", exc_info=True)


def request_shutdown(_signum: int, _frame: object) -> None:
    """Demander un arrêt propre au worker."""
    STOP_EVENT.set()
    if WORKER_HEALTH is not None:
        WORKER_HEALTH.set_ready(False)


def main() -> None:
    """Démarrer le consumer group, publier sa santé et traiter les offsets durablement."""
    global WORKER_HEALTH

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    STOP_EVENT.clear()
    health = WorkerHealth()
    WORKER_HEALTH = health
    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)
    health_server = start_worker_health_server(health)

    consumer: KafkaConsumer | None = None
    producer: KafkaProducer | None = None
    last_dependency_check = 0.0
    database_ready = False
    try:
        start_http_server(9109, addr="0.0.0.0")
        consumer = create_order_consumer()
        producer = create_producer(client_id="pme-order-audit-consumer-producer")

        while not STOP_EVENT.is_set():
            health.mark_heartbeat()
            try:
                records = consumer.poll(timeout_ms=1_000, max_records=1)
                assignment = consumer.assignment()
                if not assignment:
                    health.set_ready(False)
                else:
                    now = time.monotonic()
                    if now - last_dependency_check >= HEALTH_CHECK_INTERVAL_SECONDS:
                        with SessionLocal() as session:
                            session.execute(text("SELECT 1"))
                        retry_partitions = producer.partitions_for(get_retry_topic())
                        dead_letter_partitions = producer.partitions_for(get_dead_letter_topic())
                        database_ready = bool(retry_partitions) and bool(dead_letter_partitions)
                        last_dependency_check = now
                    health.set_ready(database_ready)

                for messages in records.values():
                    for record in messages:
                        try:
                            wait_for_retry_window(record.headers)
                        except ValueError as exc:
                            publish_dead_letter(producer, record, reason=str(exc))
                            outcome = "dead_lettered"
                        else:
                            if STOP_EVENT.is_set():
                                break
                            outcome = handle_record(record, SessionLocal, producer)
                        if outcome == "retried":
                            database_ready = False
                            last_dependency_check = 0.0
                            health.set_ready(False)
                        commit_record(consumer, record)
                        LOGGER.debug(
                            "Offset traité topic=%s partition=%s offset=%s outcome=%s",
                            record.topic,
                            record.partition,
                            record.offset,
                            outcome,
                        )
                update_consumer_lag(consumer)
            except (KafkaError, SQLAlchemyError):
                health.set_ready(False)
                database_ready = False
                last_dependency_check = 0.0
                LOGGER.exception("Erreur technique du worker de consommation.")
                STOP_EVENT.wait(1)
    finally:
        health.mark_stopping()
        health_server.shutdown()
        health_server.server_close()
        if consumer is not None:
            consumer.close()
        if producer is not None:
            producer.flush(timeout=10)
            producer.close(timeout=10)
        WORKER_HEALTH = None


if __name__ == "__main__":
    main()
