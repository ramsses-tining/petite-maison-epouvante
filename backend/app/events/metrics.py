"""Métriques Prometheus du consommateur Kafka."""

from prometheus_client import Counter, Gauge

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
