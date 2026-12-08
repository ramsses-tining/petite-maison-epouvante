"""Provisionnement du client OIDC PME pour les URL locales et Codespaces.

Le domaine Codespaces change d'un environnement à l'autre. Le provisionneur
met donc à jour les URL de redirection exactes du client public pme-web à
chaque démarrage, sans wildcard et sans modifier les comptes persistés.
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

REALM = "pme"
CLIENT_ID = "pme-web"
ADMIN_REALM = "master"
ADMIN_CONSOLE_CLIENT_ID = "security-admin-console"
CODESPACES_PROXY_ORIGIN = "http://localhost:8081"
TIMEOUT_SECONDS = 10
READY_TIMEOUT_SECONDS = 180
RETRY_INTERVAL_SECONDS = 2


def _origin(value: str, label: str) -> str:
    """Valider une URL publique racine et retourner son origine."""
    parsed = urlsplit(value.strip())
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            f"{label} doit être une URL http(s) de racine, sans identifiants, chemin, "
            "paramètre ni fragment."
        )
    return f"{parsed.scheme}://{parsed.netloc}"


def build_client_settings(frontend_url: str, api_url: str) -> dict[str, list[str]]:
    """Construire des callbacks et origines CORS explicites, sans wildcard."""
    frontend_origin = _origin(frontend_url, "FRONTEND_PUBLIC_URL")
    api_origin = _origin(api_url, "API_PUBLIC_URL")

    redirect_uris = [
        "http://localhost:5173/",
        "http://127.0.0.1:5173/",
        "http://localhost:5173/silent-check-sso.html",
        "http://127.0.0.1:5173/silent-check-sso.html",
        "http://localhost:8000/docs/oauth2-redirect",
        "http://127.0.0.1:8000/docs/oauth2-redirect",
        f"{frontend_origin}/",
        f"{frontend_origin}/silent-check-sso.html",
        f"{api_origin}/docs/oauth2-redirect",
    ]
    web_origins = [
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
        frontend_origin,
        api_origin,
    ]
    return {
        "redirectUris": list(dict.fromkeys(redirect_uris)),
        "webOrigins": list(dict.fromkeys(web_origins)),
    }


def configure_admin_console_origin(
    internal_url: str,
    access_token: str,
    keycloak_admin_url: str,
) -> list[str]:
    """Autoriser l'origine exacte du hostname privé de la console Keycloak."""
    origin = _origin(keycloak_admin_url, "KEYCLOAK_ADMIN_URL")
    admin_base = f"{internal_url.rstrip('/')}/admin/realms/{ADMIN_REALM}"
    clients = _request_json(
        f"{admin_base}/clients?clientId={ADMIN_CONSOLE_CLIENT_ID}",
        access_token=access_token,
    )
    client = next(
        (
            item
            for item in clients
            if isinstance(item, dict) and item.get("clientId") == ADMIN_CONSOLE_CLIENT_ID
        ),
        None,
    )
    if not isinstance(client, dict) or not isinstance(client.get("id"), str):
        raise RuntimeError(
            f"Le client {ADMIN_CONSOLE_CLIENT_ID} est introuvable dans {ADMIN_REALM}."
        )
    client_id = client["id"]
    representation = _request_json(f"{admin_base}/clients/{client_id}", access_token=access_token)
    origins = representation.get("webOrigins")
    if not isinstance(origins, list):
        origins = []

    # The Codespaces forwarding proxy can rewrite the browser Origin to the
    # local target origin before forwarding the request to Keycloak. Keep the
    # public browser origin as well, but explicitly allow only this exact
    # loopback origin for the forwarded Keycloak port (never a wildcard).
    required_origins = [origin]
    if os.environ.get("CODESPACES", "").lower() == "true":
        required_origins.append(CODESPACES_PROXY_ORIGIN)

    for required_origin in required_origins:
        if required_origin not in origins:
            origins.append(required_origin)
    representation["webOrigins"] = origins
    _request_json(
        f"{admin_base}/clients/{client_id}",
        method="PUT",
        payload=representation,
        access_token=access_token,
        expected_status=(204,),
    )

    # Relire la configuration depuis Keycloak : un HTTP 204 confirme la requête,
    # mais pas que l'origine exacte est bien persistée et utilisée par le serveur.
    persisted = _request_json(
        f"{admin_base}/clients/{client_id}",
        access_token=access_token,
    )
    persisted_origins = persisted.get("webOrigins")
    if not isinstance(persisted_origins, list) or not all(
        required_origin in persisted_origins for required_origin in required_origins
    ):
        raise RuntimeError(
            "Keycloak n'a pas persisté toutes les origines CORS attendues pour "
            f"{ADMIN_CONSOLE_CLIENT_ID} : {required_origins!r}."
        )

    for required_origin in required_origins:
        print(f"Origine de la console Keycloak vérifiée après écriture : {required_origin}")
    return persisted_origins


def _request(
    url: str,
    *,
    method: str = "GET",
    form: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    access_token: str | None = None,
) -> tuple[int, bytes]:
    """Envoyer une requête HTTP à Keycloak sans journaliser les secrets."""
    data: bytes | None = None
    headers = {"Accept": "application/json"}
    if form is not None:
        data = urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if access_token:
        headers["Authorization"] = f"Bearer {access_token}"

    request = Request(url, data=data, headers=headers, method=method)
    try:
        with urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()


def _request_json(
    url: str,
    *,
    method: str = "GET",
    form: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    access_token: str | None = None,
    expected_status: tuple[int, ...] = (200,),
) -> Any:
    status_code, body = _request(
        url,
        method=method,
        form=form,
        payload=payload,
        access_token=access_token,
    )
    if status_code not in expected_status:
        description = body.decode("utf-8", errors="replace")[:400]
        raise RuntimeError(
            f"Keycloak a retourné HTTP {status_code} pour {method} {url}: "
            f"{description or 'réponse vide'}"
        )
    if not body:
        return {}
    try:
        return json.loads(body)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"Réponse JSON invalide reçue depuis {url}.") from error


def wait_for_keycloak(management_url: str) -> None:
    """Attendre que Keycloak ait terminé son initialisation."""
    ready_url = f"{management_url.rstrip('/')}/health/ready"
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    last_error = "aucune réponse"

    while time.monotonic() < deadline:
        try:
            status_code, _body = _request(ready_url)
            if status_code == 200:
                print("Keycloak est prêt sur son interface de management.")
                return
            last_error = f"HTTP {status_code}"
        except (URLError, TimeoutError, OSError) as error:
            last_error = str(error)
        time.sleep(RETRY_INTERVAL_SECONDS)

    raise RuntimeError(
        f"Keycloak n'est pas devenu prêt en {READY_TIMEOUT_SECONDS} secondes "
        f"({last_error}). Consulte les journaux du service Keycloak."
    )


def _admin_token(internal_url: str, username: str, password: str) -> str:
    """Obtenir un jeton d'administration depuis le realm master."""
    payload = _request_json(
        f"{internal_url.rstrip('/')}/realms/master/protocol/openid-connect/token",
        method="POST",
        form={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": username,
            "password": password,
        },
    )
    token = payload.get("access_token") if isinstance(payload, dict) else None
    if not isinstance(token, str) or not token:
        raise RuntimeError("Keycloak n'a pas fourni de jeton administrateur.")
    return token


def configure_client(
    *,
    internal_url: str,
    management_url: str,
    admin_username: str,
    admin_password: str,
    frontend_url: str,
    api_url: str,
    keycloak_public_url: str,
    keycloak_admin_url: str | None = None,
) -> dict[str, list[str]]:
    """Mettre à jour les origines OIDC de la boutique et de la console admin."""
    settings = build_client_settings(frontend_url, api_url)
    wait_for_keycloak(management_url)
    token = _admin_token(internal_url, admin_username, admin_password)
    admin_base = f"{internal_url.rstrip('/')}/admin/realms/{REALM}"

    clients = _request_json(
        f"{admin_base}/clients?clientId={CLIENT_ID}",
        access_token=token,
    )
    client = next(
        (item for item in clients if isinstance(item, dict) and item.get("clientId") == CLIENT_ID),
        None,
    )
    if not isinstance(client, dict) or not isinstance(client.get("id"), str):
        raise RuntimeError(f"Le client OIDC {CLIENT_ID} est introuvable dans le realm {REALM}.")

    client_id = client["id"]
    representation = _request_json(
        f"{admin_base}/clients/{client_id}",
        access_token=token,
    )
    if representation.get("publicClient") is not True:
        raise RuntimeError(f"Le client {CLIENT_ID} doit rester un client OIDC public.")
    if representation.get("standardFlowEnabled") is not True:
        raise RuntimeError(f"Le flux Authorization Code doit rester activé sur {CLIENT_ID}.")

    attributes = representation.get("attributes")
    if not isinstance(attributes, dict):
        attributes = {}
    attributes["pkce.code.challenge.method"] = "S256"
    representation["attributes"] = attributes
    representation.update(settings)

    _request_json(
        f"{admin_base}/clients/{client_id}",
        method="PUT",
        payload=representation,
        access_token=token,
        expected_status=(204,),
    )

    print(f"Client {CLIENT_ID} configuré avec des redirections exactes :")
    for redirect_uri in settings["redirectUris"]:
        print(f"  - {redirect_uri}")
    print("Origines CORS explicites configurées ; PKCE S256 conservé.")
    configure_admin_console_origin(internal_url, token, keycloak_admin_url or keycloak_public_url)
    return settings


def main() -> int:
    """Lire les paramètres Compose et appliquer la configuration OIDC."""
    try:
        configure_client(
            internal_url=os.environ.get("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080"),
            management_url=os.environ.get("KEYCLOAK_MANAGEMENT_URL", "http://keycloak:9000"),
            admin_username=os.environ.get("KEYCLOAK_ADMIN_USERNAME", "admin"),
            admin_password=os.environ["KEYCLOAK_ADMIN_PASSWORD"],
            frontend_url=os.environ.get("FRONTEND_PUBLIC_URL", "http://localhost:5173"),
            api_url=os.environ.get("API_PUBLIC_URL", "http://localhost:8000"),
            keycloak_public_url=os.environ.get("KEYCLOAK_PUBLIC_URL", "http://localhost:8081"),
            keycloak_admin_url=os.environ.get("KEYCLOAK_ADMIN_URL"),
        )
    except KeyError as error:
        print(f"Variable d'environnement obligatoire absente : {error.args[0]}.", file=sys.stderr)
        return 1
    except (RuntimeError, ValueError, URLError, TimeoutError, OSError) as error:
        print(f"Échec du provisionnement OIDC Keycloak : {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
