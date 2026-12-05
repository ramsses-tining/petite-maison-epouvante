"""Relais Outbox vers Kafka avec une livraison au moins une fois."""

from __future__ import annotations

import json
import logging
import os
import signal
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Event
from typing import Protocol

from kafka import KafkaProducer
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session, aliased, sessionmaker

from app.db.session import SessionLocal
from app.events.config import get_bootstrap_servers, get_orders_topic
from app.events.kafka_client import create_producer
from app.health import WorkerHealth, start_worker_health_server
from app.models.outbox_event import OutboxEvent

logger = logging.getLogger("pme.outbox_relay")


class DeliveryFuture(Protocol):
    """Future retourné par le producteur Kafka."""

    def get(self, timeout: float | None = None) -> object:
        """Attendre l'accusé de réception du broker."""


class Producer(Protocol):
    """Interface minimale du producteur, également utilisée par les tests."""

    def send(self, topic: str, *, key: bytes, value: bytes) -> DeliveryFuture:
        """Envoyer un message avec une clé de partitionnement."""


@dataclass(frozen=True)
class BatchResult:
    """Résumé d'une lecture du journal Outbox."""

    attempted: int
    published: int
    failed: bool


def serialize_event(event: OutboxEvent) -> bytes:
    """Construire une enveloppe JSON versionnée sans identité ni donnée sensible."""
    envelope = {
        "event_id": str(event.id),
        "event_type": event.event_type,
        "schema_version": event.schema_version,
        "aggregate_type": event.aggregate_type,
        "aggregate_id": str(event.aggregate_id),
        "occurred_at": event.created_at.isoformat(),
        "payload": event.payload,
    }
    return json.dumps(
        envelope,
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")


def _pending_events_statement(batch_size: int, *, now: datetime):
    """Sélectionner le premier événement non publié de chaque agrégat.

    Le NOT EXISTS préserve l'ordre des événements d'une commande. SKIP LOCKED
    permet à plusieurs relais de travailler sur des agrégats différents.
    """
    current = aliased(OutboxEvent)
    older = aliased(OutboxEvent)
    earlier_unpublished = (
        select(older.id)
        .where(
            older.aggregate_type == current.aggregate_type,
            older.aggregate_id == current.aggregate_id,
            older.published_at.is_(None),
            or_(
                older.created_at < current.created_at,
                and_(
                    older.created_at == current.created_at,
                    older.id < current.id,
                ),
            ),
        )
        .correlate(current)
        .exists()
    )
    retry_ready = or_(
        current.next_attempt_at.is_(None),
        current.next_attempt_at <= now,
    )
    return (
        select(current)
        .where(
            current.published_at.is_(None),
            retry_ready,
            ~earlier_unpublished,
        )
        .order_by(current.created_at.asc(), current.id.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )


def publish_pending_batch(
    session_factory: sessionmaker[Session],
    producer: Producer,
    *,
    topic: str,
    batch_size: int = 20,
    delivery_timeout_seconds: float = 30.0,
    now: datetime | None = None,
) -> BatchResult:
    """Publier les événements en attente et les marquer après ACK du broker.

    Un crash après l'ACK Kafka mais avant le commit PostgreSQL peut produire un
    doublon au redémarrage : les futurs consommateurs doivent dédupliquer avec
    event_id. Aucun exactly-once global n'est promis.
    """
    if batch_size < 1:
        raise ValueError("batch_size doit être supérieur ou égal à 1.")
    if delivery_timeout_seconds <= 0:
        raise ValueError("delivery_timeout_seconds doit être positif.")

    current_time = now or datetime.now(UTC)
    attempted = 0
    published = 0
    failed = False

    with session_factory() as session:
        with session.begin():
            events = session.scalars(_pending_events_statement(batch_size, now=current_time)).all()
            for event in events:
                attempted += 1
                try:
                    producer.send(
                        topic,
                        key=str(event.aggregate_id).encode("utf-8"),
                        value=serialize_event(event),
                    ).get(timeout=delivery_timeout_seconds)
                except Exception as exc:
                    event.attempts += 1
                    retry_delay = min(5 * (2 ** min(event.attempts - 1, 6)), 300)
                    event.next_attempt_at = current_time + timedelta(seconds=retry_delay)
                    event.last_error = f"{type(exc).__name__}: {exc}"[:500]
                    logger.warning(
                        "Publication Kafka impossible pour l'événement %s ; "
                        "il reste dans l'Outbox.",
                        event.id,
                        exc_info=True,
                    )
                    failed = True
                    break
                else:
                    event.attempts += 1
                    event.published_at = current_time
                    event.next_attempt_at = None
                    event.last_error = None
                    published += 1

    return BatchResult(attempted=attempted, published=published, failed=failed)


def _positive_float(name: str, default: str) -> float:
    value = float(os.environ.get(name, default))
    if value <= 0:
        raise ValueError(f"{name} doit être strictement positif.")
    return value


def _positive_int(name: str, default: str) -> int:
    value = int(os.environ.get(name, default))
    if value < 1:
        raise ValueError(f"{name} doit être supérieur ou égal à 1.")
    return value


def _build_producer(bootstrap_servers: list[str], delivery_timeout_ms: int) -> KafkaProducer:
    """Construire le producteur Outbox via la fabrique TLS/SCRAM commune."""
    request_timeout_ms = max(1000, min(10_000, delivery_timeout_ms // 2))
    return create_producer(
        client_id="petite-maison-epouvante-outbox-relay",
        bootstrap_servers=bootstrap_servers,
        request_timeout_ms=request_timeout_ms,
        delivery_timeout_ms=delivery_timeout_ms,
        max_block_ms=min(10_000, delivery_timeout_ms),
        linger_ms=5,
    )


def main() -> None:
    """Démarrer le relais, exposer sa santé et gérer SIGTERM/SIGINT."""
    logging.basicConfig(
        level=os.environ.get("LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    try:
        bootstrap_servers = get_bootstrap_servers(default="kafka:19092")
    except ValueError as exc:
        raise ValueError("KAFKA_BOOTSTRAP_SERVERS ne peut pas être vide.") from exc

    topic = get_orders_topic()
    batch_size = _positive_int("OUTBOX_BATCH_SIZE", "20")
    poll_interval = _positive_float("OUTBOX_POLL_INTERVAL_SECONDS", "2")
    delivery_timeout = _positive_float("KAFKA_DELIVERY_TIMEOUT_SECONDS", "30")
    delivery_timeout_ms = int(delivery_timeout * 1000)

    stop_event = Event()
    health = WorkerHealth()
    health_server = start_worker_health_server(health)

    def request_stop(signum: int, _frame: object) -> None:
        logger.info("Signal %s reçu ; arrêt du relais demandé.", signum)
        health.set_ready(False)
        stop_event.set()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)

    producer: KafkaProducer | None = None
    consecutive_failures = 0
    logger.info(
        "Relais Outbox démarré : brokers=%s topic=%s batch_size=%s",
        ",".join(bootstrap_servers),
        topic,
        batch_size,
    )
    try:
        while not stop_event.is_set():
            health.mark_heartbeat()
            try:
                if producer is None:
                    producer = _build_producer(bootstrap_servers, delivery_timeout_ms)
                partitions = producer.partitions_for(topic)
                if not partitions:
                    raise RuntimeError("Kafka n'a retourné aucune partition pour le topic Outbox.")
                result = publish_pending_batch(
                    SessionLocal,
                    producer,
                    topic=topic,
                    batch_size=batch_size,
                    delivery_timeout_seconds=delivery_timeout,
                )
                health.set_ready(not result.failed)
            except Exception:
                health.set_ready(False)
                logger.exception(
                    "Erreur du relais Outbox ou connexion Kafka/PostgreSQL indisponible."
                )
                if producer is not None:
                    producer.close(timeout=delivery_timeout)
                    producer = None
                result = BatchResult(attempted=0, published=0, failed=True)

            if result.published:
                logger.info("%s événement(s) publié(s) dans %s.", result.published, topic)

            if result.failed:
                consecutive_failures += 1
                delay = min(poll_interval * (2 ** min(consecutive_failures - 1, 5)), 60.0)
            else:
                consecutive_failures = 0
                delay = poll_interval if result.attempted == 0 else 0.0

            if delay:
                stop_event.wait(delay)
    finally:
        health.mark_stopping()
        health_server.shutdown()
        health_server.server_close()
        if producer is not None:
            logger.info("Arrêt du producteur Kafka.")
            producer.close(timeout=delivery_timeout)


if __name__ == "__main__":
    main()
