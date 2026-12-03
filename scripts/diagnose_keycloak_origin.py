#!/usr/bin/env python3
"""Diagnose Keycloak Origin validation through the public Codespaces URL.

No credentials or real authorization code are used. A synthetic invalid code
is sent so that an accepted Origin should reach the normal OAuth invalid_grant
response (HTTP 400) instead of the Origin rejection (HTTP 403).
"""

from __future__ import annotations

import json
import os
import secrets
import sys
from email.message import Message
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

TIMEOUT_SECONDS = 15
ROOT_DIR = Path(__file__).resolve().parents[1]


def public_keycloak_url() -> str:
    """Read KEYCLOAK_PUBLIC_URL without sourcing or printing the .env file."""
    value = os.environ.get("KEYCLOAK_PUBLIC_URL", "").strip()
    if not value:
        env_file = ROOT_DIR / ".env"
        if env_file.is_file():
            for line in env_file.read_text(encoding="utf-8").splitlines():
                key, separator, raw_value = line.partition("=")
                if separator and key.strip() == "KEYCLOAK_PUBLIC_URL":
                    value = raw_value.strip().strip('"').strip("'")
                    break

    if not value:
        raise RuntimeError(
            "KEYCLOAK_PUBLIC_URL est absent de l'environnement et de .env. "
            "Exécute d'abord bash scripts/dev-up.sh."
        )

    parsed = urlsplit(value)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("KEYCLOAK_PUBLIC_URL doit être une URL racine http(s).")
    return f"{parsed.scheme}://{parsed.netloc}"


def request(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, Message, bytes]:
    """Perform an HTTP request while preserving non-2xx response bodies."""
    request_headers = {
        "User-Agent": "PME-Keycloak-Origin-Diagnostic/1.0",
        **(headers or {}),
    }
    http_request = Request(url, data=data, headers=request_headers)
    try:
        with urlopen(http_request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        return error.code, error.headers, error.read()
    except URLError as error:
        raise RuntimeError(f"Impossible de joindre {url}: {error.reason}") from error


def print_hostname_debug(base_url: str) -> None:
    """Display Keycloak's temporary proxy/hostname diagnostic when enabled."""
    url = f"{base_url}/realms/master/hostname-debug"
    try:
        status, _headers, body = request(url)
    except RuntimeError as error:
        print(f"Diagnostic hostname-debug indisponible : {error}")
        return

    if status == 200:
        print("\n=== Keycloak hostname-debug ===")
        print(body.decode("utf-8", errors="replace")[:6000])
    elif status == 404:
        print(
            "\nhostname-debug : HTTP 404. Pour l'activer temporairement, "
            "consulte docs/20-deploiement-et-diagnostic.md."
        )
    else:
        print(f"hostname-debug : HTTP {status}.")


def main() -> int:
    try:
        base_url = public_keycloak_url()
    except RuntimeError as error:
        print(f"ERREUR : {error}", file=sys.stderr)
        return 2

    parsed = urlsplit(base_url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    console_url = f"{base_url}/admin/master/console/"
    token_url = f"{base_url}/realms/master/protocol/openid-connect/token"

    print("=== Diagnostic Keycloak / Codespaces ===")
    print(f"URL publique : {base_url}")
    print(f"Origin testé : {origin}")
    print("Aucun mot de passe, cookie, jeton ou code OAuth réel n'est utilisé.")

    discovery_url = f"{base_url}/realms/master/.well-known/openid-configuration"
    try:
        status, _headers, body = request(discovery_url)
    except RuntimeError as error:
        print(f"ERREUR découverte OIDC : {error}", file=sys.stderr)
        return 2
    if status != 200:
        print(f"ERREUR découverte OIDC : HTTP {status}.", file=sys.stderr)
        print(body.decode("utf-8", errors="replace")[:1000])
        return 2

    try:
        discovery = json.loads(body)
    except json.JSONDecodeError:
        print("ERREUR : découverte OIDC non JSON.", file=sys.stderr)
        return 2

    expected_issuer = f"{base_url}/realms/master"
    issuer = discovery.get("issuer")
    print(f"Issuer publié : {issuer}")
    if issuer != expected_issuer:
        print(
            "ERREUR : l'issuer publié ne correspond pas à l'URL publique attendue.",
            file=sys.stderr,
        )
        return 2

    print_hostname_debug(base_url)

    # A deliberately invalid code distinguishes Origin rejection (403) from
    # normal OAuth code validation (400 invalid_grant).
    payload = urlencode(
        {
            "grant_type": "authorization_code",
            "client_id": "security-admin-console",
            "code": "pme-origin-diagnostic-invalid-code",
            "redirect_uri": console_url,
            "code_verifier": secrets.token_urlsafe(48),
        }
    ).encode("utf-8")

    try:
        status, response_headers, response_body = request(
            token_url,
            data=payload,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Origin": origin,
                "Referer": console_url,
            },
        )
    except RuntimeError as error:
        print(f"ERREUR test du token endpoint : {error}", file=sys.stderr)
        return 2

    response_text = response_body.decode("utf-8", errors="replace")
    print("\n=== Test du token endpoint public ===")
    print(f"HTTP : {status}")
    for header in (
        "Content-Type",
        "Access-Control-Allow-Origin",
        "Access-Control-Allow-Credentials",
        "Vary",
    ):
        value = response_headers.get(header)
        if value:
            print(f"{header}: {value}")

    try:
        response_json = json.loads(response_body)
    except json.JSONDecodeError:
        response_json = None

    if status == 403 or "invalid origin" in response_text.lower():
        print(
            "ÉCHEC : Keycloak rejette l'Origin avant la validation du code OAuth.",
            file=sys.stderr,
        )
        print(response_text[:1000])
        return 2

    if status == 400 and isinstance(response_json, dict):
        if response_json.get("error") == "invalid_grant":
            print(
                "OK : l'Origin a été accepté. Keycloak a atteint la validation OAuth "
                "et a rejeté uniquement le code fictif."
            )
            return 0

    print(
        "RÉSULTAT INATTENDU : la réponse ne correspond ni à Invalid origin, "
        "ni au invalid_grant attendu.",
        file=sys.stderr,
    )
    print(response_text[:1000])
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
