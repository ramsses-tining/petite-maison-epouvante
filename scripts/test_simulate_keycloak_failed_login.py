#!/usr/bin/env python3
"""Unit tests for the Codespaces authentication used by the OIDC failure probe."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

import httpx
from simulate_keycloak_failed_login import (
    ExactHostForwardedPortAuth,
    build_public_keycloak_auth,
    request_with_public_port_auth,
    describe_discovery_failure,
 )


class ExactHostForwardedPortAuthTests(unittest.TestCase):
    def setUp(self) -> None:
        self.host = "test-codespace-8443.app.github.dev"
        self.auth = ExactHostForwardedPortAuth(
            self.host,
            {"X-Github-Token": "never-print-this-token"},
        )

    def test_sends_token_only_to_the_exact_https_codespaces_host(self) -> None:
        headers = self.auth.headers_for(f"https://{self.host}/realms/pme")
        self.assertEqual(headers, {"X-Github-Token": "never-print-this-token"})

    def test_does_not_send_token_to_another_host(self) -> None:
        self.assertEqual(
            self.auth.headers_for("https://login.example.net/continue"),
            {},
        )

    def test_does_not_send_token_over_http_or_an_alternate_port(self) -> None:
        self.assertEqual(self.auth.headers_for(f"http://{self.host}/"), {})
        self.assertEqual(self.auth.headers_for(f"https://{self.host}:444/"), {})

    def test_manual_redirect_does_not_forward_token_to_another_host(self) -> None:
        seen_headers: list[tuple[str, str | None, str | None, str | None]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_headers.append(
                (
                    request.url.host,
                    request.headers.get("X-Github-Token"),
                    request.headers.get("Origin"),
                    request.headers.get("Referer"),
                )
            )
            if request.url.host == self.host:
                return httpx.Response(
                    302,
                    headers={"Location": "https://login.example.net/continue"},
                )
            return httpx.Response(200, json={"ok": True})

        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            response = request_with_public_port_auth(
                client,
                "GET",
                f"https://{self.host}/start",
                public_auth=self.auth,
                headers={
                    "Origin": f"https://{self.host}",
                    "Referer": f"https://{self.host}/login",
                },
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            seen_headers,
            [
                (
                    self.host,
                    "never-print-this-token",
                    f"https://{self.host}",
                    f"https://{self.host}/login",
                ),
                ("login.example.net", None, None, None),
            ],
        )

    def test_builds_auth_for_the_codespaces_traefik_port(self) -> None:
        environment = {
            "CODESPACES": "true",
            "CODESPACE_NAME": "test-codespace",
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev",
            "GITHUB_TOKEN": "ghu-test-session-token",
        }
        with patch.dict(os.environ, environment, clear=True):
            auth = build_public_keycloak_auth(f"https://{self.host}")

        self.assertIsInstance(auth, ExactHostForwardedPortAuth)
        assert isinstance(auth, ExactHostForwardedPortAuth)
        self.assertEqual(auth.host, self.host)

    def test_identifies_a_codespaces_gateway_404_without_printing_body(self) -> None:
        response = httpx.Response(
            404,
            headers={
                "content-type": "text/html",
                "server": "github.com",
                "x-served-by": "tunnels-prod-rel-region-cluster",
            },
            text="<html>private tunnel error with session details</html>",
        )

        details = describe_discovery_failure(response)

        self.assertIn("HTTP 404", details)
        self.assertIn("x-served-by=tunnels-prod-rel-region-cluster", details)
        self.assertIn("passerelle de ports Codespaces", details)
        self.assertNotIn("session details", details)

    def test_identifies_a_traefik_404(self) -> None:
        response = httpx.Response(404, headers={"server": "Traefik"})

        details = describe_discovery_failure(response)

        self.assertIn("réponse Traefik", details)

    def test_local_execution_needs_no_codespaces_authentication(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            auth = build_public_keycloak_auth("http://localhost:8443")

        self.assertIsNone(auth)


if __name__ == "__main__":
    unittest.main()
