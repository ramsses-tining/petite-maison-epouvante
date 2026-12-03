#!/usr/bin/env python3
"""Unit tests for the private Codespaces port authentication helper."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from diagnose_keycloak_origin import forwarded_port_headers


class ForwardedPortHeadersTests(unittest.TestCase):
    def test_adds_github_token_for_exact_codespace_keycloak_host(self) -> None:
        environment = {
            "CODESPACES": "true",
            "CODESPACE_NAME": "test-codespace",
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev",
            "GITHUB_TOKEN": "test-token-value",
        }
        with patch.dict(os.environ, environment, clear=True):
            headers = forwarded_port_headers(
                "https://test-codespace-8081.app.github.dev"
            )

        self.assertEqual(headers, {"X-Github-Token": "test-token-value"})

    def test_rejects_missing_github_token_for_private_port(self) -> None:
        environment = {
            "CODESPACES": "true",
            "CODESPACE_NAME": "test-codespace",
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev",
        }
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "GITHUB_TOKEN est absent"):
                forwarded_port_headers("https://test-codespace-8081.app.github.dev")

    def test_rejects_a_different_codespace_host(self) -> None:
        environment = {
            "CODESPACES": "true",
            "CODESPACE_NAME": "test-codespace",
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev",
            "GITHUB_TOKEN": "test-token-value",
        }
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "ne correspond pas"):
                forwarded_port_headers("https://another-codespace-8081.app.github.dev")

    def test_local_environment_does_not_send_github_token(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                forwarded_port_headers("http://localhost:8081"),
                {},
            )


if __name__ == "__main__":
    unittest.main()
