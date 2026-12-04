"""Métriques Prometheus des workers Kafka."""

from prometheus_client import Counter, Gauge

OUTBOX_EVENTS_PUBLISHED = Counter(
    "pme_outbox_events_published",
    "Nombre d'événements Outbox confirmés par Kafka.",
)
OUTBOX_PUBLISH_FAILURES = Counter(
    "pme_outbox_publish_failures",
    "Nombre d'échecs de publication Outbox.",
)
OUTBOX_EVENTS_PENDING = Gauge(
    "pme_outbox_events_pending",
    "Nombre d'événements Outbox qui attendent encore une publication.",
)
ORDER_EVENTS_PROCESSED = Counter(
    "pme_order_events_processed",
    "Nombre d'événements de commande persistés par le consommateur.",
)
ORDER_EVENTS_DUPLICATED = Counter(
    "pme_order_events_duplicated",
    "Nombre d'événements de commande déjà présents dans la table d'audit.",
)
ORDER_EVENTS_RETRIED = Counter(
    "pme_order_events_retried",
    "Nombre de messages envoyés vers le topic de reprise.",
)
ORDER_EVENTS_DEAD_LETTERED = Counter(
    "pme_order_events_dead_lettered",
    "Nombre de messages publiés dans la dead-letter queue.",
)
ORDER_EVENTS_CONSUMER_LAG = Gauge(
    "pme_order_events_consumer_lag",
    "Nombre de messages encore en attente par topic et partition.",
    ("topic", "partition"),
)
