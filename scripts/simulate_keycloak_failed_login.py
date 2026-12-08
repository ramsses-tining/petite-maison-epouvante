#!/usr/bin/env python3
"""Générer un vrai événement Keycloak LOGIN_ERROR sans toucher aux comptes métier.

Le script crée un compte jetable, effectue une authentification Authorization Code
+ PKCE avec un mot de passe volontairement incorrect, vérifie le refus puis attend
que Prometheus scrappe l'augmentation du compteur d'échecs. Le compte est supprimé
dans tous les cas. Aucun nom d'utilisateur ou secret n'est envoyé à Prometheus.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

import httpx
from diagnose_keycloak_origin import forwarded_port_headers
from test_keycloak_auth_flow import (
    CLIENT_ID,
    REALM,
    REDIRECT_URI,
    admin_request,
    create_admin_token,
    create_test_user,
    extract_login_form,
)


class ExactHostForwardedPortAuth:
    """Hold private-port credentials and expose them only to the exact HTTPS host."""

    def __init__(self, host: str, headers: dict[str, str]) -> None:
        self.host = host.lower()
        self.headers = dict(headers)

    def headers_for(self, url: str) -> dict[str, str]:
        parsed = urlsplit(url)
        if (
            parsed.scheme == "https"
            and (parsed.hostname or "").lower() == self.host
            and parsed.port in {None, 443}
        ):
            return dict(self.headers)
        return {}


def build_public_keycloak_auth(public_url: str) -> ExactHostForwardedPortAuth | None:
    """Use Codespaces' private-port authentication only for the public Traefik host."""
    headers = forwarded_port_headers(
        public_url,
        expected_port=int(os.environ.get("PME_EDGE_PORT", "18765")),
    )
    if not headers:
        return None

    parsed = urlsplit(public_url)
    host = parsed.hostname
    if parsed.scheme != "https" or not host or parsed.port not in {None, 443}:
        raise RuntimeError(
            "L'URL publique Keycloak de Codespaces doit être une URL HTTPS standard valide."
        )
    return ExactHostForwardedPortAuth(host, headers)


def request_with_public_port_auth(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    public_auth: ExactHostForwardedPortAuth | None = None,
    data: dict[str, str] | None = None,
    headers: dict[str, str] | None = None,
    max_redirects: int = 10,
) -> httpx.Response:
    """Follow redirects manually and re-add the private token only on its exact host."""
    current_method = method.upper()
    current_url = url
    current_data = data
    base_headers = dict(headers or {})

    for _ in range(max_redirects + 1):
        request_headers = dict(base_headers)
        if public_auth is not None:
            request_headers.update(public_auth.headers_for(current_url))

        response = client.request(
            current_method,
            current_url,
            data=current_data,
            headers=request_headers,
            follow_redirects=False,
        )
        if response.status_code not in {301, 302, 303, 307, 308}:
            return response

        location = response.headers.get("Location")
        if not location:
            raise RuntimeError(f"Redirection HTTP {response.status_code} sans en-tête Location.")

        previous_host = (urlsplit(current_url).hostname or "").lower()
        next_url = urljoin(current_url, location)
        next_host = (urlsplit(next_url).hostname or "").lower()
        if next_host != previous_host:
            for header_name in (
                "Authorization",
                "Cookie",
                "Origin",
                "Referer",
                "X-Github-Token",
            ):
                base_headers.pop(header_name, None)
                base_headers.pop(header_name.lower(), None)
        current_url = next_url

        if response.status_code == 303 or (
            response.status_code in {301, 302} and current_method == "POST"
        ):
            current_method = "GET"
            current_data = None
            for header_name in (
                "Content-Type",
                "content-type",
                "Content-Length",
                "content-length",
            ):
                base_headers.pop(header_name, None)

    raise RuntimeError(f"Trop de redirections lors de la requête OIDC (maximum {max_redirects}).")


def describe_discovery_failure(response: httpx.Response) -> str:
    """Describe the source of a failed OIDC discovery without exposing response bodies."""
    details = [f"HTTP {response.status_code}"]
    for header_name in ("content-type", "server", "x-served-by", "via"):
        value = response.headers.get(header_name)
        if value:
            details.append(f"{header_name}={value}")

    served_by = response.headers.get("x-served-by")
    server = response.headers.get("server", "")
    if served_by:
        details.append(
            "diagnostic=réponse identifiée par la passerelle de ports Codespaces; "
            "vérifier le GITHUB_TOKEN de session et le transfert du port privé Traefik"
        )
    elif "traefik" in server.lower():
        details.append("diagnostic=réponse Traefik; vérifier l'Ingress /realms/pme")
    return "; ".join(details)


def prometheus_query(prometheus_url: str, expression: str) -> float:
    """Lire la somme d'une expression instantanée depuis l'API Prometheus."""
    url = f"{prometheus_url}/api/v1/query?{urlencode({'query': expression})}"
    with urlopen(url, timeout=10) as response:
        payload = json.loads(response.read().decode("utf-8"))

    if payload.get("status") != "success":
        raise RuntimeError("Prometheus n'a pas accepté la requête de métrique.")

    rows = payload.get("data", {}).get("result", [])
    return sum(float(row["value"][1]) for row in rows if row.get("value"))


def authorize_with_invalid_password(
    authorization_endpoint: str,
    username: str,
    invalid_password: str,
    public_auth: ExactHostForwardedPortAuth | None = None,
) -> None:
    """Effectuer une tentative de formulaire réelle et confirmer le refus OAuth."""
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    state = secrets.token_urlsafe(24)
    query = urlencode(
        {
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": "openid",
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )

    with httpx.Client(
        timeout=20,
        follow_redirects=False,
        trust_env=False,
    ) as browser:
        authorization_response = request_with_public_port_auth(
            browser,
            "GET",
            f"{authorization_endpoint}?{query}",
            public_auth=public_auth,
        )
        if authorization_response.status_code != 200:
            raise RuntimeError(
                "Keycloak n'a pas affiché le formulaire de connexion "
                f"(HTTP {authorization_response.status_code})."
            )

        # Le test utilise localhost en HTTP. On reproduit l'exception navigateur
        # pour les cookies Secure sur loopback sans assouplir un domaine distant.
        for cookie in browser.cookies.jar:
            if cookie.domain.lstrip(".") in {"localhost", "localhost.local"}:
                cookie.secure = False

        login_url = str(authorization_response.url)
        action, fields = extract_login_form(authorization_response.text, login_url)
        fields["username"] = username
        fields["password"] = invalid_password

        parts = urlsplit(login_url)
        origin = f"{parts.scheme}://{parts.netloc}"
        response = request_with_public_port_auth(
            browser,
            "POST",
            action,
            public_auth=public_auth,
            data=fields,
            headers={"Origin": origin, "Referer": login_url},
        )

        callback_query = parse_qs(urlsplit(str(response.url)).query)
        if callback_query.get("code"):
            raise RuntimeError(
                "Keycloak a accepté le mot de passe de sonde alors qu'un refus était attendu."
            )

        if response.status_code != 200:
            raise RuntimeError(
                "La tentative de connexion invalide n'a pas renvoyé la page de refus "
                f"attendue (HTTP {response.status_code})."
            )

        # Une erreur d'identifiants renvoie le formulaire de connexion, sans code OAuth.
        try:
            extract_login_form(response.text, str(response.url))
        except RuntimeError as error:
            raise RuntimeError(
                "Keycloak n'a pas réaffiché le formulaire après le refus attendu."
            ) from error


def trigger_anonymous_api_denial(api_url: str) -> None:
    """Créer une vraie réponse HTTP 401 sur une route protégée de l'API."""
    request = Request(f"{api_url}/auth/me")
    try:
        with urlopen(request, timeout=10) as response:
            status_code = response.status
    except HTTPError as error:
        status_code = error.code

    if status_code != 401:
        raise RuntimeError(f"GET /auth/me sans jeton devait répondre HTTP 401, reçu {status_code}.")

    print("FastAPI a refusé la requête anonyme avec HTTP 401.")


def main() -> int:
    api_url = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    keycloak_url = os.environ.get("KEYCLOAK_PUBLIC_URL", "http://127.0.0.1:8081").rstrip("/")
    keycloak_admin_url = os.environ.get("KEYCLOAK_INTERNAL_URL", keycloak_url).rstrip("/")
    prometheus_url = os.environ.get("PROMETHEUS_URL", "http://127.0.0.1:9090").rstrip("/")
    admin_username = os.environ.get("KEYCLOAK_ADMIN_USERNAME", "admin")
    admin_password = os.environ.get("KEYCLOAK_ADMIN_PASSWORD")
    wait_seconds = int(os.environ.get("KEYCLOAK_METRICS_WAIT_SECONDS", "60"))

    if not admin_password:
        raise RuntimeError("KEYCLOAK_ADMIN_PASSWORD est obligatoire pour créer le compte jetable.")

    public_auth = build_public_keycloak_auth(keycloak_url)
    discovery_url = f"{keycloak_url}/realms/{REALM}/.well-known/openid-configuration"
    with httpx.Client(
        timeout=15,
        follow_redirects=False,
        trust_env=False,
    ) as public_client:
        discovery_response = request_with_public_port_auth(
            public_client,
            "GET",
            discovery_url,
            public_auth=public_auth,
        )
        if discovery_response.status_code != 200:
            raise RuntimeError(
                "Découverte OIDC publique inaccessible "
                f"({describe_discovery_failure(discovery_response)})."
            )
        discovery = discovery_response.json()

    expected_issuer = f"{keycloak_url}/realms/{REALM}"
    if discovery.get("issuer") != expected_issuer:
        raise RuntimeError("L'émetteur OIDC Keycloak ne correspond pas à l'URL configurée.")

    authorization_endpoint = discovery.get("authorization_endpoint")
    if not isinstance(authorization_endpoint, str):
        raise RuntimeError("Endpoint authorization_endpoint absent de la découverte OIDC.")
    if public_auth is not None:
        authorization_host = (urlsplit(authorization_endpoint).hostname or "").lower()
        if authorization_host != public_auth.host:
            raise RuntimeError(
                "L'endpoint authorization_endpoint ne pointe pas vers le port privé "
                "Traefik de ce Codespace. Aucun jeton de transfert ne sera envoyé "
                "à un autre hôte."
            )

    failed_login_metric = (
        'sum(keycloak_user_events_total{job="keycloak",realm="pme",'
        'event="login",error!=""}) or vector(0)'
    )
    http_denials_metric = 'sum(http_requests_total{job="fastapi",status="401"}) or vector(0)'

    admin_token = create_admin_token(keycloak_admin_url, admin_username, admin_password)
    username = f"pme-metrics-probe-{secrets.token_hex(8)}"
    valid_password = secrets.token_urlsafe(32)
    user_id: str | None = None

    try:
        user_id = create_test_user(keycloak_admin_url, admin_token, username, valid_password)
        failed_login_before = prometheus_query(prometheus_url, failed_login_metric)
        denied_requests_before = prometheus_query(prometheus_url, http_denials_metric)

        trigger_anonymous_api_denial(api_url)
        authorize_with_invalid_password(
            authorization_endpoint,
            username,
            secrets.token_urlsafe(32),
            public_auth=public_auth,
        )
        print("Keycloak a refusé la tentative de connexion au compte éphémère (aucun code OAuth).")

        deadline = time.monotonic() + wait_seconds
        failed_login_after = failed_login_before
        denied_requests_after = denied_requests_before
        while time.monotonic() < deadline:
            time.sleep(3)
            failed_login_after = prometheus_query(prometheus_url, failed_login_metric)
            denied_requests_after = prometheus_query(prometheus_url, http_denials_metric)
            if (
                failed_login_after > failed_login_before
                and denied_requests_after > denied_requests_before
            ):
                print(
                    "Métrique Keycloak LOGIN_ERROR confirmée par Prometheus : "
                    f"{failed_login_before:g} -> {failed_login_after:g}."
                )
                print(
                    "Métrique FastAPI HTTP 401 confirmée par Prometheus : "
                    f"{denied_requests_before:g} -> {denied_requests_after:g}."
                )
                return 0

        raise RuntimeError(
            "Les métriques de refus n'ont pas toutes augmenté dans le délai imparti. "
            f"Keycloak LOGIN_ERROR={failed_login_before:g}->{failed_login_after:g}; "
            f"API HTTP 401={denied_requests_before:g}->{denied_requests_after:g}. "
            "Vérifier le label status exact, la configuration KC_EVENT_METRICS_USER_* "
            "et les cibles de scrape Prometheus."
        )
    finally:
        if user_id:
            result = admin_request(
                keycloak_admin_url,
                admin_token,
                f"users/{user_id}",
                method="DELETE",
            )
            if result[0] != 204:
                print(
                    "AVERTISSEMENT : le compte de sonde n'a pas pu être supprimé "
                    f"(HTTP {result[0]})."
                )
            else:
                print("Compte Keycloak éphémère supprimé.")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        raise SystemExit(f"Échec du scénario LOGIN_ERROR : {error}") from error
