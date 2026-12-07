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
)


class ExactHostForwardedPortAuthTests(unittest.TestCase):
    def test_sends_token_only_to_the_expected_codespaces_host(self) -> None:
        auth = ExactHostForwardedPortAuth(
            "test-codespace-8443.app.github.dev",
            {"X-Github-Token": "never-print-this-token"},
        )
        request = httpx.Request(
            "GET",
            "https://test-codespace-8443.app.github.dev/realms/pme",
        )

        authenticated = next(auth.auth_flow(request))

        self.assertEqual(
            authenticated.headers.get("X-Github-Token"),
            "never-print-this-token",
        )

    def test_does_not_send_token_to_a_redirected_external_host(self) -> None:
        auth = ExactHostForwardedPortAuth(
            "test-codespace-8443.app.github.dev",
            {"X-Github-Token": "never-print-this-token"},
        )
        request = httpx.Request("GET", "https://login.example.net/login")

        redirected = next(auth.auth_flow(request))

        self.assertNotIn("X-Github-Token", redirected.headers)

    def test_does_not_forward_token_across_an_httpx_redirect(self) -> None:
        expected_host = "test-codespace-8443.app.github.dev"
        seen_headers: list[tuple[str, str | None]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            seen_headers.append(
                (request.url.host, request.headers.get("X-Github-Token"))
            )
            if request.url.host == expected_host:
                return httpx.Response(
                    302,
                    headers={"Location": "https://login.example.net/continue"},
                )
            return httpx.Response(200, json={"ok": True})

        auth = ExactHostForwardedPortAuth(
            expected_host,
            {"X-Github-Token": "never-print-this-token"},
        )
        with httpx.Client(
            transport=httpx.MockTransport(handler),
            follow_redirects=True,
            auth=auth,
        ) as client:
            response = client.get(f"https://{expected_host}/start")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            seen_headers,
            [
                (expected_host, "never-print-this-token"),
                ("login.example.net", None),
            ],
        )

    def test_builds_auth_for_the_codespaces_traefik_port(self) -> None:
        environment = {
            "CODESPACES": "true",
            "CODESPACE_NAME": "test-codespace",
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev",
            "GITHUB_TOKEN": "test-token",
        }
        with patch.dict(os.environ, environment, clear=True):
            auth = build_public_keycloak_auth(
                "https://test-codespace-8443.app.github.dev"
            )

        self.assertIsInstance(auth, ExactHostForwardedPortAuth)
        assert isinstance(auth, ExactHostForwardedPortAuth)
        self.assertEqual(auth.host, "test-codespace-8443.app.github.dev")

    def test_local_execution_needs_no_codespaces_authentication(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            auth = build_public_keycloak_auth("http://localhost:8443")

        self.assertIsNone(auth)


if __name__ == "__main__":
    unittest.main()
