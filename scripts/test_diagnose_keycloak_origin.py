#!/usr/bin/env python3
"""Unit tests for authentication of private GitHub Codespaces forwarded ports."""

from __future__ import annotations

import os
import subprocess
import unittest
from unittest.mock import patch

from diagnose_keycloak_origin import forwarded_port_headers


class ForwardedPortHeadersTests(unittest.TestCase):
    def setUp(self) -> None:
        self.environment = {
            "CODESPACES": "true",
            "CODESPACE_NAME": "test-codespace",
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev",
            "GITHUB_TOKEN": "test-token-value",
        }

    def test_adds_github_token_for_exact_codespace_keycloak_host(self) -> None:
        with patch.dict(os.environ, self.environment, clear=True):
            headers = forwarded_port_headers("https://test-codespace-8081.app.github.dev")

        self.assertEqual(headers, {"X-Github-Token": "test-token-value"})

    def test_supports_the_public_traefik_port_8443(self) -> None:
        with patch.dict(os.environ, self.environment, clear=True):
            headers = forwarded_port_headers(
                "https://test-codespace-8443.app.github.dev",
                expected_port=8443,
            )

        self.assertEqual(headers, {"X-Github-Token": "test-token-value"})

    def test_rejects_a_different_codespace_host(self) -> None:
        with patch.dict(os.environ, self.environment, clear=True):
            with self.assertRaisesRegex(RuntimeError, "ne correspond pas"):
                forwarded_port_headers(
                    "https://another-codespace-8443.app.github.dev",
                    expected_port=8443,
                )

    def test_rejects_missing_github_token_when_gh_cli_is_unavailable(self) -> None:
        environment = dict(self.environment)
        environment.pop("GITHUB_TOKEN")
        with (
            patch.dict(os.environ, environment, clear=True),
            patch("diagnose_keycloak_origin.shutil.which", return_value=None),
        ):
            with self.assertRaisesRegex(RuntimeError, "Aucun jeton GitHub disponible"):
                forwarded_port_headers(
                    "https://test-codespace-8443.app.github.dev",
                    expected_port=8443,
                )

    def test_can_read_token_from_authenticated_gh_cli(self) -> None:
        environment = dict(self.environment)
        environment.pop("GITHUB_TOKEN")
        with (
            patch.dict(os.environ, environment, clear=True),
            patch("diagnose_keycloak_origin.shutil.which", return_value="/usr/bin/gh"),
            patch(
                "diagnose_keycloak_origin.subprocess.run",
                return_value=subprocess.CompletedProcess(
                    args=["gh", "auth", "token"], returncode=0, stdout="gh-test-token\n", stderr=""
                ),
            ) as run,
        ):
            headers = forwarded_port_headers(
                "https://test-codespace-8443.app.github.dev",
                expected_port=8443,
            )

        self.assertEqual(headers, {"X-Github-Token": "gh-test-token"})
        run.assert_called_once()

    def test_local_environment_does_not_send_github_token(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                forwarded_port_headers("http://localhost:8081"),
                {},
            )


if __name__ == "__main__":
    unittest.main()
