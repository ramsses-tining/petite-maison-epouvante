"""Sondes HTTP simples pour les processus worker."""

from __future__ import annotations

import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class WorkerHealth:
    """État de disponibilité piloté par le thread métier du worker."""

    def __init__(self, *, stale_after_seconds: float = 120.0) -> None:
        if stale_after_seconds <= 0:
            raise ValueError("stale_after_seconds doit être strictement positif.")
        self._lock = threading.Lock()
        self._ready = False
        self._stopping = False
        self._last_heartbeat = time.monotonic()
        self._stale_after_seconds = stale_after_seconds

    def mark_heartbeat(self) -> None:
        """Indiquer que la boucle métier progresse toujours."""
        with self._lock:
            self._last_heartbeat = time.monotonic()

    def set_ready(self, ready: bool) -> None:
        """Mettre à jour la disponibilité après vérification des dépendances."""
        with self._lock:
            self._ready = bool(ready) and not self._stopping

    def mark_stopping(self) -> None:
        """Retirer immédiatement le worker du trafic lors d'un arrêt gracieux."""
        with self._lock:
            self._ready = False
            self._stopping = True

    def is_live(self) -> bool:
        """Détecter un processus dont la boucle métier ne progresse plus."""
        with self._lock:
            fresh = time.monotonic() - self._last_heartbeat <= self._stale_after_seconds
            return fresh and not self._stopping

    def is_ready(self) -> bool:
        """Vérifier la disponibilité déclarée et la fraîcheur du heartbeat."""
        with self._lock:
            fresh = time.monotonic() - self._last_heartbeat <= self._stale_after_seconds
            return self._ready and fresh and not self._stopping


def start_worker_health_server(
    health: WorkerHealth,
    *,
    port: int = 9108,
) -> ThreadingHTTPServer:
    """Démarrer les endpoints /health/live et /health/ready sur le port dédié."""

    class HealthHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            if self.path == "/health/live":
                available = health.is_live()
            elif self.path == "/health/ready":
                available = health.is_ready()
            else:
                self.send_response(HTTPStatus.NOT_FOUND)
                self.end_headers()
                return

            status = HTTPStatus.OK if available else HTTPStatus.SERVICE_UNAVAILABLE
            body = b"ok\n" if available else b"unavailable\n"
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *_args: object) -> None:
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), HealthHandler)
    server.daemon_threads = True
    thread = threading.Thread(
        target=server.serve_forever,
        kwargs={"poll_interval": 0.2},
        name="pme-worker-health",
        daemon=True,
    )
    thread.start()
    return server
