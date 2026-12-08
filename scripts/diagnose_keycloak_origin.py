#!/usr/bin/env python3
"""Diagnose Keycloak Origin validation through the private Codespaces URL.

No Keycloak credentials or real authorization code are used. In Codespaces,
the private forwarded port is accessed with the environment-provided
GITHUB_TOKEN via X-Github-Token. The token is never printed or persisted.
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
from urllib.request import HTTPRedirectHandler, Request, build_opener

TIMEOUT_SECONDS = 15
ROOT_DIR = Path(__file__).resolve().parents[1]


class NoRedirectHandler(HTTPRedirectHandler):
    """Do not forward the private-port authentication header to a redirect host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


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


def forwarded_port_headers(base_url: str, *, expected_port: int = 8081) -> dict[str, str]:
    """Authenticate requests to the exact private forwarded port of this Codespace."""
    if not 1 <= expected_port <= 65535:
        raise ValueError("expected_port doit être compris entre 1 et 65535.")
    codespace_name = os.environ.get("CODESPACE_NAME", "").strip()
    if not codespace_name:
        if os.environ.get("CODESPACES", "").lower() == "true":
            raise RuntimeError(
                "CODESPACES est actif mais CODESPACE_NAME est absent. "
                "Ouvre un terminal dans le Codespace puis relance le diagnostic."
            )
        return {}

    forwarding_domain = os.environ.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "").strip()
    if not forwarding_domain:
        raise RuntimeError(
            "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN est absent. "
            "Relance le diagnostic depuis le terminal du Codespace."
        )

    expected_host = f"{codespace_name}-{expected_port}.{forwarding_domain}".lower()
    actual_host = (urlsplit(base_url).hostname or "").lower()
    if actual_host != expected_host:
        raise RuntimeError(
            f"KEYCLOAK_PUBLIC_URL ne correspond pas au port {expected_port} de ce Codespace. "
            "Exécute bash scripts/dev-up.sh puis relance le diagnostic."
        )

    # Les tunnels privés Codespaces exigent le jeton de session GITHUB_TOKEN
    # (ghu_...). GH_TOKEN et gh auth token sont des identifiants GitHub CLI/API
    # et ne remplacent pas le jeton éphémère d'accès au tunnel.
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        raise RuntimeError(
            "GITHUB_TOKEN est absent. Le port transféré privé exige le jeton "
            "éphémère de cette session Codespaces. Vérifie que tu exécutes ce "
            "script dans le terminal du Codespace et que le port 8443 est bien "
            "transféré. GH_TOKEN et gh auth token ne remplacent pas ce jeton. "
            "Ne rends pas le port public et ne colle jamais le jeton dans le terminal."
        )
    if not token.startswith("ghu_"):
        raise RuntimeError(
            "GITHUB_TOKEN est présent mais ne correspond pas au format du jeton "
            "de session Codespaces attendu (préfixe ghu_). Le script refuse "
            "d'utiliser un jeton GitHub CLI/API pour le tunnel privé. "
            "Ne colle jamais le jeton dans le terminal."
        )

    return {"X-Github-Token": token}


def request(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
) -> tuple[int, Message, bytes]:
    """Perform HTTP without following redirects or leaking the port token."""
    request_headers = {
        "User-Agent": "PME-Keycloak-Origin-Diagnostic/1.1",
        **(headers or {}),
    }
    http_request = Request(url, data=data, headers=request_headers)
    opener = build_opener(NoRedirectHandler())
    try:
        with opener.open(http_request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        return error.code, error.headers, error.read()
    except URLError as error:
        raise RuntimeError(f"Impossible de joindre {url}: {error.reason}") from error


def report_non_json_response(label: str, status: int, headers: Message, body: bytes) -> None:
    """Explain unexpected HTML/redirect responses without dumping their contents."""
    content_type = headers.get("Content-Type", "absent")
    print(f"ERREUR {label} : HTTP {status}, Content-Type {content_type}.", file=sys.stderr)
    is_html = "html" in content_type.lower() or body.lstrip().lower().startswith(
        (b"<!doctype html", b"<html")
    )
    if is_html:
        print(
            "Une page HTML a été reçue à la place du JSON Keycloak. "
            "Dans Codespaces, vérifie que le diagnostic utilise GITHUB_TOKEN "
            "via X-Github-Token et que le port 8081 reste privé.",
            file=sys.stderr,
        )
    elif status in {301, 302, 303, 307, 308}:
        print(
            "Une redirection a été bloquée volontairement pour ne pas transmettre "
            "l'authentification du port privé à un autre hôte.",
            file=sys.stderr,
        )


def print_hostname_debug(base_url: str, headers: dict[str, str]) -> None:
    """Display Keycloak's temporary proxy/hostname diagnostic when enabled."""
    url = f"{base_url}/realms/master/hostname-debug"
    try:
        status, _response_headers, body = request(url, headers=headers)
    except RuntimeError as error:
        print(f"Diagnostic hostname-debug indisponible : {error}")
        return

    if status == 200:
        print("\n=== Keycloak hostname-debug ===")
        debug_text = body.decode("utf-8", errors="replace")
        for name, value in headers.items():
            if name.lower() == "x-github-token" and value:
                debug_text = debug_text.replace(value, "[JETON MASQUÉ]")
        print(debug_text[:6000])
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
        port_headers = forwarded_port_headers(base_url)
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
    if port_headers:
        print("Port Codespaces privé : authentification X-Github-Token active.")
    print("Aucun mot de passe, cookie, jeton Keycloak ou code OAuth réel n'est utilisé.")

    discovery_url = f"{base_url}/realms/master/.well-known/openid-configuration"
    try:
        status, response_headers, body = request(discovery_url, headers=port_headers)
    except RuntimeError as error:
        print(f"ERREUR découverte OIDC : {error}", file=sys.stderr)
        return 2
    if status != 200:
        report_non_json_response("découverte OIDC", status, response_headers, body)
        return 2

    try:
        discovery = json.loads(body)
    except json.JSONDecodeError:
        report_non_json_response("découverte OIDC non JSON", status, response_headers, body)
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

    print_hostname_debug(base_url, port_headers)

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
                **port_headers,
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
        if response_json is not None:
            print(json.dumps(response_json, ensure_ascii=False)[:1000])
        else:
            report_non_json_response(
                "token endpoint non JSON", status, response_headers, response_body
            )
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
    if response_json is not None:
        print(json.dumps(response_json, ensure_ascii=False)[:1000])
    else:
        report_non_json_response("token endpoint non JSON", status, response_headers, response_body)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
