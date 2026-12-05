"""Tests unitaires des endpoints de santé des workers."""

from __future__ import annotations

import time
from urllib.error import HTTPError
from urllib.request import urlopen

from app.health import WorkerHealth, start_worker_health_server


def request_status(url: str) -> int:
    try:
        with urlopen(url, timeout=2) as response:
            return response.status
    except HTTPError as exc:
        return exc.code


def test_worker_health_requires_dependencies_and_fresh_heartbeat() -> None:
    health = WorkerHealth(stale_after_seconds=0.02)

    assert health.is_live() is True
    assert health.is_ready() is False

    health.set_ready(True)
    assert health.is_ready() is True

    time.sleep(0.03)
    assert health.is_live() is False
    assert health.is_ready() is False


def test_worker_health_shutdown_marks_worker_unavailable() -> None:
    health = WorkerHealth()
    health.set_ready(True)

    health.mark_stopping()

    assert health.is_live() is False
    assert health.is_ready() is False


def test_worker_health_http_endpoints_return_expected_statuses() -> None:
    health = WorkerHealth()
    server = start_worker_health_server(health, port=0)
    base_url = f"http://127.0.0.1:{server.server_address[1]}"

    try:
        assert request_status(f"{base_url}/health/live") == 200
        assert request_status(f"{base_url}/health/ready") == 503
        assert request_status(f"{base_url}/unknown") == 404

        health.set_ready(True)
        assert request_status(f"{base_url}/health/ready") == 200

        health.mark_stopping()
        assert request_status(f"{base_url}/health/live") == 503
        assert request_status(f"{base_url}/health/ready") == 503
    finally:
        server.shutdown()
        server.server_close()
