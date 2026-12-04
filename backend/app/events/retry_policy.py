"""Délais de reprise bornés pour le relais et le consommateur."""

from math import pow


def outbox_retry_delay_seconds(attempt: int) -> int:
    """Retourner un backoff exponentiel de 5 s à 5 min pour l'Outbox."""
    if attempt < 1:
        raise ValueError("Le numéro de tentative doit être positif.")
    return min(5 * int(pow(2, attempt - 1)), 300)


def consumer_retry_delay_seconds(attempt: int) -> int:
    """Retourner un backoff exponentiel de 1 s à 1 min pour Kafka."""
    if attempt < 1:
        raise ValueError("Le numéro de tentative doit être positif.")
    return min(int(pow(2, attempt - 1)), 60)
