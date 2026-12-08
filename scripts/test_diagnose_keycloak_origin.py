#!/usr/bin/env python3
"""Unit tests for authentication of private GitHub Codespaces forwarded ports."""

from __future__ import annotations

import os
import unittest
from unittest.mock import patch

from diagnose_keycloak_origin import forwarded_port_headers


class ForwardedPortHeadersTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = {
            "CODESPACES": "true",
            "CODESPACE_NAME": "test-codespace",
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev",
            "GITHUB_TOKEN": "ghu_test-session-token",
        }

    def test_adds_codespaces_session_token_for_exact_keycloak_host(self) -> None:
        with patch.dict(os.environ, self.environment, clear=True):
            headers = forwarded_port_headers("https://test-codespace-8081.app.github.dev")

        self.assertEqual(headers, {"X-Github-Token": "ghu_test-session-token"})

    def test_supports_the_public_traefik_port_18765(self) -> None:
        with patch.dict(os.environ, self.environment, clear=True):
            headers = forwarded_port_headers(
                "https://test-codespace-18765.app.github.dev",
                expected_port=18765,
            )

        self.assertEqual(headers, {"X-Github-Token": "ghu_test-session-token"})

    def test_rejects_a_different_codespace_host(self) -> None:
        with patch.dict(os.environ, self.environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "ne correspond pas"):
                forwarded_port_headers(
                    "https://another-codespace-18765.app.github.dev",
                    expected_port=18765,
                )

    def test_does_not_substitute_gh_token_for_codespaces_session_token(self) -> None:
        environment = dict(self.environment)
        environment.pop("GITHUB_TOKEN")
        environment["GH_TOKEN"] = "ghp-personal-api-token"
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "GITHUB_TOKEN est absent"):
                forwarded_port_headers(
                    "https://test-codespace-18765.app.github.dev",
                    expected_port=18765,
                )

    def test_rejects_a_github_cli_token_in_github_token_variable(self) -> None:
        environment = dict(self.environment)
        environment["GITHUB_TOKEN"] = "ghp-personal-api-token"
        with patch.dict(os.environ, environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "préfixe ghu_"):
                forwarded_port_headers(
                    "https://test-codespace-18765.app.github.dev",
                    expected_port=18765,
                )

    def test_local_environment_does_not_send_github_token(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                forwarded_port_headers("http://localhost:8081"),
                {},
            )


if __name__ == "__main__":
    unittest.main()
