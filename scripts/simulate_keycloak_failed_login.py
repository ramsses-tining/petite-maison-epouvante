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
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

import httpx

from test_keycloak_auth_flow import (
    CLIENT_ID,
    REDIRECT_URI,
    REALM,
    admin_request,
    create_admin_token,
    create_test_user,
    extract_login_form,
)


class LoginFormParser(HTMLParser):
    """Repérer le formulaire de connexion et ses champs cachés."""

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict[str, str]] = []
        self._action: str | None = None
        self._fields: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "form":
            self._action = values.get("action") or ""
            self._fields = {}
        elif tag == "input" and self._action is not None:
            name = values.get("name")
            field_type = (values.get("type") or "text").lower()
            if name and (field_type == "hidden" or name in {"username", "password"}):
                self._fields[name] = values.get("value") or ""

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._action is not None:
            self.forms.append({"action": self._action, **self._fields})
            self._action = None
            self._fields = {}


def prometheus_query(prometheus_url: str, expression: str) -> float:
    """Lire la somme d'une expression instantanée depuis l'API Prometheus."""
    from urllib.parse import urlencode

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
        follow_redirects=True,
        trust_env=False,
    ) as browser:
        authorization_response = browser.get(f"{authorization_endpoint}?{query}")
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
        response = browser.post(
            action,
            data=fields,
            headers={"Origin": origin, "Referer": login_url},
            follow_redirects=True,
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


def main() -> int:
    keycloak_url = os.environ.get(
        "KEYCLOAK_PUBLIC_URL", "http://127.0.0.1:8081"
    ).rstrip("/")
    prometheus_url = os.environ.get(
        "PROMETHEUS_URL", "http://127.0.0.1:9090"
    ).rstrip("/")
    admin_username = os.environ.get("KEYCLOAK_ADMIN_USERNAME", "admin")
    admin_password = os.environ.get("KEYCLOAK_ADMIN_PASSWORD")
    wait_seconds = int(os.environ.get("KEYCLOAK_METRICS_WAIT_SECONDS", "60"))

    if not admin_password:
        raise RuntimeError("KEYCLOAK_ADMIN_PASSWORD est obligatoire pour créer le compte jetable.")

    discovery_url = f"{keycloak_url}/realms/{REALM}/.well-known/openid-configuration"
    with urlopen(discovery_url, timeout=15) as response:
        discovery = json.loads(response.read().decode("utf-8"))

    expected_issuer = f"{keycloak_url}/realms/{REALM}"
    if discovery.get("issuer") != expected_issuer:
        raise RuntimeError("L'émetteur OIDC Keycloak ne correspond pas à l'URL configurée.")

    authorization_endpoint = discovery.get("authorization_endpoint")
    if not isinstance(authorization_endpoint, str):
        raise RuntimeError("Endpoint authorization_endpoint absent de la découverte OIDC.")

    metric = (
        'sum(keycloak_user_events_total{job="keycloak",realm="pme",'
        'event="login",error!=""}) or vector(0)'
    )

    admin_token = create_admin_token(keycloak_url, admin_username, admin_password)
    username = f"pme-metrics-probe-{secrets.token_hex(8)}"
    valid_password = secrets.token_urlsafe(32)
    user_id: str | None = None

    try:
        user_id = create_test_user(keycloak_url, admin_token, username, valid_password)
        before = prometheus_query(prometheus_url, metric)

        authorize_with_invalid_password(
            authorization_endpoint,
            username,
            secrets.token_urlsafe(32),
        )
        print("Keycloak a refusé la tentative de connexion au compte éphémère (aucun code OAuth).")

        deadline = time.monotonic() + wait_seconds
        after = before
        while time.monotonic() < deadline:
            time.sleep(3)
            after = prometheus_query(prometheus_url, metric)
            if after > before:
                print(
                    "Métrique Keycloak LOGIN_ERROR confirmée par Prometheus : "
                    f"{before:g} -> {after:g}."
                )
                return 0

        raise RuntimeError(
            "Keycloak a refusé la connexion, mais le compteur Prometheus "
            f"LOGIN_ERROR n'a pas augmenté pendant {wait_seconds}s (valeur {after:g}, "
            f"référence {before:g}). Vérifier KC_FEATURE_USER_EVENT_METRICS, "
            "KC_EVENT_METRICS_USER_EVENTS et le job de scrape Keycloak."
        )
    finally:
        if user_id:
            result = admin_request(
                keycloak_url,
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
