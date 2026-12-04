"""Tests unitaires de l'initialisation des topics Kafka."""

from typing import Any

from app.ops import kafka_topic_init


def test_main_creates_orders_retry_and_dlq_topics_from_list_metadata(
    monkeypatch: Any,
) -> None:
    """KafkaAdminClient.list_topics() renvoie une liste, pas un set."""
    created_topics: dict[str, dict[str, object]] = {}
    close_calls = 0

    class FakeAdmin:
        def list_topics(self) -> list[str]:
            return list(created_topics)

        def create_topics(
            self,
            topics: dict[str, dict[str, object]],
            *,
            timeout_ms: int,
            wait_for_metadata: bool,
        ) -> None:
            assert timeout_ms == 15_000
            assert wait_for_metadata is True
            created_topics.update(topics)

        def close(self) -> None:
            nonlocal close_calls
            close_calls += 1

    monkeypatch.setattr(kafka_topic_init, "KafkaAdminClient", lambda **_kwargs: FakeAdmin())
    monkeypatch.setenv("KAFKA_BOOTSTRAP_SERVERS", "kafka:19092")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_CREATED", "orders.created.v1")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_RETRY", "orders.created.retry.v1")
    monkeypatch.setenv("KAFKA_TOPIC_ORDERS_DLQ", "orders.created.dlq.v1")

    kafka_topic_init.main()

    assert set(created_topics) == {
        "orders.created.v1",
        "orders.created.retry.v1",
        "orders.created.dlq.v1",
    }
    assert all(topic["num_partitions"] == 3 for topic in created_topics.values())
    assert all(topic["replication_factor"] == 1 for topic in created_topics.values())
    assert close_calls == 1


def test_main_does_not_recreate_existing_topics(monkeypatch: Any) -> None:
    """Une seconde exécution de l'init est idempotente."""
    existing_topics = {
        "orders.created.v1",
        "orders.created.retry.v1",
        "orders.created.dlq.v1",
    }
    create_calls = 0

    class FakeAdmin:
        def list_topics(self) -> list[str]:
            return list(existing_topics)

        def create_topics(self, _topics: object, **_kwargs: object) -> None:
            nonlocal create_calls
            create_calls += 1

        def close(self) -> None:
            pass

    monkeypatch.setattr(kafka_topic_init, "KafkaAdminClient", lambda **_kwargs: FakeAdmin())
    kafka_topic_init.main()

    assert create_calls == 0
