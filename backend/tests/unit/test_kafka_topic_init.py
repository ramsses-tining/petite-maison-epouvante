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


def test_main_retries_when_broker_is_temporarily_unavailable(
    monkeypatch: Any,
) -> None:
    from kafka.errors import KafkaError

    attempts = 0
    close_calls = 0
    expected = {
        "orders.created.v1",
        "orders.created.retry.v1",
        "orders.created.dlq.v1",
    }

    class FakeAdmin:
        def list_topics(self) -> list[str]:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise KafkaError("broker starting")
            return list(expected)

        def close(self) -> None:
            nonlocal close_calls
            close_calls += 1

    monkeypatch.setattr(kafka_topic_init, "KafkaAdminClient", lambda **_kwargs: FakeAdmin())
    monkeypatch.setattr(kafka_topic_init, "sleep", lambda _seconds: None)
    monkeypatch.setattr(kafka_topic_init, "monotonic", lambda: 0.0)

    kafka_topic_init.main()

    assert attempts == 2
    assert close_calls == 2


def test_main_treats_topic_created_by_another_initializer_as_success(
    monkeypatch: Any,
) -> None:
    from kafka.errors import TopicAlreadyExistsError

    existing: set[str] = set()
    create_calls = 0

    class FakeAdmin:
        def list_topics(self) -> list[str]:
            return list(existing)

        def create_topics(self, topics: dict[str, Any], **_kwargs: Any) -> None:
            nonlocal create_calls
            create_calls += 1
            existing.update(topics)
            raise TopicAlreadyExistsError("created concurrently")

        def close(self) -> None:
            return None

    monkeypatch.setattr(kafka_topic_init, "KafkaAdminClient", lambda **_kwargs: FakeAdmin())
    monkeypatch.setattr(kafka_topic_init, "monotonic", lambda: 0.0)

    kafka_topic_init.main()

    assert create_calls == 1
    assert existing == {
        "orders.created.v1",
        "orders.created.retry.v1",
        "orders.created.dlq.v1",
    }


def test_main_fails_after_startup_deadline_and_closes_admin(
    monkeypatch: Any,
) -> None:
    from kafka.errors import KafkaError

    close_calls = 0
    times = iter((0.0, 61.0))

    class FakeAdmin:
        def list_topics(self) -> list[str]:
            raise KafkaError("broker unavailable")

        def close(self) -> None:
            nonlocal close_calls
            close_calls += 1

    monkeypatch.setattr(kafka_topic_init, "KafkaAdminClient", lambda **_kwargs: FakeAdmin())
    monkeypatch.setattr(kafka_topic_init, "monotonic", lambda: next(times))

    import pytest

    with pytest.raises(RuntimeError, match="après 60 secondes") as error:
        kafka_topic_init.main()

    assert isinstance(error.value.__cause__, KafkaError)
    assert close_calls == 1
