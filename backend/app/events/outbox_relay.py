"""Relais transactionnel Outbox vers Kafka."""

import logging
import signal
import threading
from datetime import UTC, datetime, timedelta

from prometheus_client import start_http_server
from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from app.db.session import SessionLocal
from app.events.config import get_orders_topic
from app.events.contracts import serialize_outbox_event
from app.events.kafka_client import create_producer
from app.events.metrics import (
    OUTBOX_EVENTS_PENDING,
    OUTBOX_EVENTS_PUBLISHED,
    OUTBOX_PUBLISH_FAILURES,
)
from app.events.retry_policy import outbox_retry_delay_seconds
from app.models.outbox_event import OutboxEvent

LOGGER = logging.getLogger("pme.outbox_relay")
STOP_EVENT = threading.Event()
BATCH_SIZE = 25
PRODUCER_ACK_TIMEOUT_SECONDS = 30


def publish_one_pending_event(
    session_factory: sessionmaker,
    producer: object,
    *,
    now: datetime | None = None,
) -> str | None:
    """Publier un événement éligible puis enregistrer l'accusé Kafka en base."""
    current_time = now or datetime.now(UTC)

    with session_factory() as session:
        with session.begin():
            statement = (
                select(OutboxEvent)
                .where(
                    OutboxEvent.published_at.is_(None),
                    or_(
                        OutboxEvent.next_attempt_at.is_(None),
                        OutboxEvent.next_attempt_at <= current_time,
                    ),
                )
                .order_by(OutboxEvent.created_at, OutboxEvent.id)
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            event = session.scalar(statement)
            if event is None:
                pending = (
                    session.scalar(
                        select(func.count())
                        .select_from(OutboxEvent)
                        .where(OutboxEvent.published_at.is_(None))
                    )
                    or 0
                )
                OUTBOX_EVENTS_PENDING.set(pending)
                return None

            try:
                producer.send(
                    get_orders_topic(),
                    key=str(event.aggregate_id).encode("ascii"),
                    value=serialize_outbox_event(event),
                ).get(timeout=PRODUCER_ACK_TIMEOUT_SECONDS)
            except Exception as exc:
                event.attempts += 1
                event.next_attempt_at = current_time + timedelta(
                    seconds=outbox_retry_delay_seconds(event.attempts)
                )
                event.last_error = f"{type(exc).__name__}: {exc}"[:500]
                OUTBOX_PUBLISH_FAILURES.inc()
                outcome = "retry_scheduled"
                LOGGER.warning(
                    "Publication Outbox échouée event_id=%s attempt=%s error=%s",
                    event.id,
                    event.attempts,
                    type(exc).__name__,
                )
            else:
                event.published_at = current_time
                event.next_attempt_at = None
                event.last_error = None
                OUTBOX_EVENTS_PUBLISHED.inc()
                outcome = "published"
                LOGGER.info("Événement Outbox publié event_id=%s", event.id)

            pending = (
                session.scalar(
                    select(func.count())
                    .select_from(OutboxEvent)
                    .where(OutboxEvent.published_at.is_(None))
                )
                or 0
            )
            OUTBOX_EVENTS_PENDING.set(pending)
            return outcome


def publish_batch(
    session_factory: sessionmaker,
    producer: object,
    *,
    batch_size: int = BATCH_SIZE,
) -> int:
    """Traiter un lot borné d'événements, sans bloquer les autres workers."""
    processed = 0
    for _ in range(batch_size):
        outcome = publish_one_pending_event(session_factory, producer)
        if outcome is None:
            break
        processed += 1
    return processed


def request_shutdown(_signum: int, _frame: object) -> None:
    """Demander un arrêt propre au worker."""
    STOP_EVENT.set()


def main() -> None:
    """Démarrer le relais et publier les événements jusqu'à l'arrêt du conteneur."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)
    start_http_server(9108, addr="0.0.0.0")
    producer = create_producer(client_id="pme-outbox-relay")

    try:
        while not STOP_EVENT.is_set():
            try:
                processed = publish_batch(SessionLocal, producer)
            except SQLAlchemyError:
                LOGGER.exception("Erreur PostgreSQL pendant le traitement de l'Outbox.")
                processed = 0
            if processed == 0:
                STOP_EVENT.wait(1)
    finally:
        producer.flush(timeout=10)
        producer.close(timeout=10)


if __name__ == "__main__":
    main()
