"""Délais de reprise bornés pour le consommateur Kafka."""


def consumer_retry_delay_seconds(attempt: int) -> int:
    """Retourner un backoff exponentiel de 1 s à 60 s."""
    if attempt < 1:
        raise ValueError("Le numéro de tentative doit être positif.")
    return min(2 ** (attempt - 1), 60)
