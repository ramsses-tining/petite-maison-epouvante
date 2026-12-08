"""Vérifier le vrai parcours Keycloak Authorization Code + PKCE contre l'API.

Ce script est exécuté par le job Docker de CI après le démarrage de Keycloak
et de FastAPI. Il crée un utilisateur temporaire, réalise le formulaire de
connexion Keycloak avec un client PKCE public, échange le code d'autorisation,
puis vérifie le jeton via GET /auth/me. L'utilisateur de test est supprimé
même si une étape échoue.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from email.message import Message
from html.parser import HTMLParser
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

import httpx

TIMEOUT_SECONDS = 20
REALM = "pme"
CLIENT_ID = "pme-web"
ADMIN_REALM = "master"
ADMIN_CONSOLE_CLIENT_ID = "security-admin-console"
REDIRECT_URI = "http://localhost:8000/docs/oauth2-redirect"


class LoginFormParser(HTMLParser):
    """Extraire le formulaire HTML de connexion rendu par Keycloak."""

    def __init__(self) -> None:
        super().__init__()
        self.forms: list[dict[str, Any]] = []
        self._current: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        if tag == "form":
            self._current = {"action": attributes.get("action") or "", "inputs": []}
        elif tag == "input" and self._current is not None:
            self._current["inputs"].append(attributes)

    def handle_endtag(self, tag: str) -> None:
        if tag == "form" and self._current is not None:
            self.forms.append(self._current)
            self._current = None


class VisibleTextParser(HTMLParser):
    """Extraire le texte visible d'une page HTML en ignorant scripts et styles."""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._ignored_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._ignored_depth += 1

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._ignored_depth:
            self._ignored_depth -= 1

    def handle_data(self, data: str) -> None:
        value = data.strip()
        if value and not self._ignored_depth:
            self.parts.append(value)


def request_response(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    method: str | None = None,
    opener: Any = None,
) -> tuple[int, Message, bytes]:
    """Effectuer une requête HTTP et retourner aussi les réponses d'erreur."""
    request = Request(url, data=data, headers=headers or {}, method=method)
    try:
        if opener is None:
            response = urlopen(request, timeout=TIMEOUT_SECONDS)
        else:
            response = opener.open(request, timeout=TIMEOUT_SECONDS)
        with response:
            return response.status, response.headers, response.read()
    except HTTPError as error:
        return error.code, error.headers, error.read()


def request_json(
    url: str,
    *,
    data: bytes | None = None,
    headers: dict[str, str] | None = None,
    method: str | None = None,
) -> dict[str, Any]:
    """Lire une réponse JSON en faisant échouer clairement les statuts HTTP."""
    status_code, response_headers, body = request_response(
        url,
        data=data,
        headers=headers,
        method=method,
    )
    if not 200 <= status_code < 300:
        message = body.decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"Requête HTTP {status_code} sur {url}: {message}")
    try:
        return json.loads(body) if body else {}
    except json.JSONDecodeError as error:
        content_type = response_headers.get("Content-Type", "inconnu")
        raise RuntimeError(
            f"Réponse non JSON reçue depuis {url} (Content-Type: {content_type})."
        ) from error


def encode_form(values: dict[str, str]) -> bytes:
    """Encoder les paramètres d'un formulaire HTTP."""
    return urlencode(values).encode("utf-8")


def decode_unverified_claims(token: str) -> dict[str, Any]:
    """Lire les claims non vérifiés pour diagnostiquer un refus JWT de l'API."""
    segments = token.split(".")
    if len(segments) != 3:
        raise RuntimeError("Le jeton reçu n'a pas le format JWT attendu.")
    payload = segments[1]
    decoded = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
    claims = json.loads(decoded)
    if not isinstance(claims, dict):
        raise RuntimeError("Le contenu du JWT n'est pas un objet JSON.")
    return claims


def create_admin_token(keycloak_url: str, username: str, password: str) -> str:
    """Obtenir un jeton temporaire d'administration depuis le realm master."""
    token_url = f"{keycloak_url}/realms/master/protocol/openid-connect/token"
    payload = request_json(
        token_url,
        data=encode_form(
            {
                "grant_type": "password",
                "client_id": "admin-cli",
                "username": username,
                "password": password,
            }
        ),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    token = payload.get("access_token")
    if not isinstance(token, str) or not token:
        raise RuntimeError("Keycloak n'a pas fourni de jeton d'administration.")
    return token


def admin_request(
    keycloak_url: str,
    admin_token: str,
    path: str,
    *,
    data: Any = None,
    method: str = "GET",
    realm: str = REALM,
) -> tuple[int, Message, bytes]:
    """Appeler l'API d'administration d'un realm Keycloak."""
    body = json.dumps(data).encode("utf-8") if data is not None else None
    headers = {"Authorization": f"Bearer {admin_token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    return request_response(
        f"{keycloak_url}/admin/realms/{realm}/{path.lstrip('/')}",
        data=body,
        headers=headers,
        method=method,
    )


def require_admin_success(
    result: tuple[int, Message, bytes],
    expected_status: set[int],
    operation: str,
) -> bytes:
    """Vérifier le statut d'une opération d'administration."""
    status_code, _headers, body = result
    if status_code not in expected_status:
        message = body.decode("utf-8", errors="replace")[:500]
        raise RuntimeError(
            f"Échec de l'opération Keycloak « {operation} » (HTTP {status_code}): {message}"
        )
    return body


def get_default_client_scopes(
    keycloak_url: str,
    admin_token: str,
) -> set[str]:
    """Lire les scopes réellement attachés par défaut au client pme-web."""
    clients_body = require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            "clients?clientId=pme-web",
        ),
        {200},
        "lecture du client pme-web",
    )
    clients = json.loads(clients_body)
    client = next(
        (item for item in clients if item.get("clientId") == CLIENT_ID),
        None,
    )
    if not isinstance(client, dict) or not isinstance(client.get("id"), str):
        raise RuntimeError("Le client pme-web est introuvable dans le realm.")

    scopes_body = require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            f"clients/{client['id']}/default-client-scopes",
        ),
        {200},
        "lecture des scopes par défaut de pme-web",
    )
    scopes = json.loads(scopes_body)
    if not isinstance(scopes, list):
        raise RuntimeError("La liste des scopes par défaut Keycloak est invalide.")
    return {
        scope["name"]
        for scope in scopes
        if isinstance(scope, dict) and isinstance(scope.get("name"), str)
    }


def require_client_redirect_configuration(
    keycloak_url: str,
    admin_token: str,
) -> None:
    """Vérifier que le provisionneur a enregistré les callbacks locaux exacts."""
    clients_body = require_admin_success(
        admin_request(keycloak_url, admin_token, "clients?clientId=pme-web"),
        {200},
        "lecture des redirections du client pme-web",
    )
    clients = json.loads(clients_body)
    client = next(
        (item for item in clients if item.get("clientId") == CLIENT_ID),
        None,
    )
    if not isinstance(client, dict) or not isinstance(client.get("id"), str):
        raise RuntimeError("Le client pme-web est introuvable pour vérifier ses redirections.")

    representation_body = require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            f"clients/{client['id']}",
        ),
        {200},
        "lecture de la configuration du client pme-web",
    )
    representation = json.loads(representation_body)
    expected_redirects = {
        "http://localhost:5173/",
        "http://127.0.0.1:5173/",
        "http://localhost:5173/silent-check-sso.html",
        "http://127.0.0.1:5173/silent-check-sso.html",
        "http://localhost:8000/docs/oauth2-redirect",
        "http://127.0.0.1:8000/docs/oauth2-redirect",
    }
    expected_origins = {
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:8000",
        "http://127.0.0.1:8000",
    }
    redirect_uris = set(representation.get("redirectUris", []))
    web_origins = set(representation.get("webOrigins", []))
    if redirect_uris != expected_redirects:
        raise RuntimeError(
            "Les URL de redirection du client pme-web ne correspondent pas aux URL "
            f"locales attendues : {sorted(redirect_uris)!r}."
        )
    if web_origins != expected_origins:
        raise RuntimeError(
            "Les origines CORS du client pme-web ne correspondent pas aux URL "
            f"locales attendues : {sorted(web_origins)!r}."
        )
    attributes = representation.get("attributes", {})
    if attributes.get("pkce.code.challenge.method") != "S256":
        raise RuntimeError("Le client pme-web n'impose plus PKCE S256.")
    if any("*" in uri for uri in redirect_uris):
        raise RuntimeError("Une redirection OIDC trop permissive a été détectée.")

    print("Redirections et origines OIDC exactes configurées pour les ports locaux.")


def require_admin_console_origin(
    keycloak_url: str,
    admin_token: str,
) -> None:
    """Vérifier l'origine CORS du client admin avec une vraie requête au token endpoint."""
    url = urlsplit(keycloak_url)
    origin = f"{url.scheme}://{url.netloc}"
    clients_body = require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            f"clients?clientId={ADMIN_CONSOLE_CLIENT_ID}",
            realm=ADMIN_REALM,
        ),
        {200},
        "lecture du client security-admin-console",
    )
    clients = json.loads(clients_body)
    client = next(
        (
            item
            for item in clients
            if isinstance(item, dict) and item.get("clientId") == ADMIN_CONSOLE_CLIENT_ID
        ),
        None,
    )
    if not isinstance(client, dict) or not isinstance(client.get("id"), str):
        raise RuntimeError("Le client security-admin-console est introuvable dans master.")

    representation_body = require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            f"clients/{client['id']}",
            realm=ADMIN_REALM,
        ),
        {200},
        "lecture de l'origine CORS de security-admin-console",
    )
    representation = json.loads(representation_body)
    web_origins = representation.get("webOrigins")
    if not isinstance(web_origins, list) or origin not in web_origins:
        raise RuntimeError(
            "L'origine publique Keycloak n'est pas enregistrée sur security-admin-console : "
            f"{origin}."
        )

    # Une autorisation dans la représentation Admin API ne suffit pas à valider
    # le comportement CORS du navigateur : on interroge le même endpoint que
    # celui qui répond « Invalid origin » dans la console d'administration.
    token_url = f"{keycloak_url}/realms/{ADMIN_REALM}/protocol/openid-connect/token"
    status_code, _response_headers, body = request_response(
        token_url,
        data=encode_form(
            {
                "grant_type": "authorization_code",
                "client_id": ADMIN_CONSOLE_CLIENT_ID,
                "code": "invalid-cors-probe",
                "redirect_uri": f"{keycloak_url}/admin/master/console/",
                "code_verifier": secrets.token_urlsafe(48),
            }
        ),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": origin,
        },
        method="POST",
    )
    if status_code == 403 or b"Invalid origin" in body:
        raise RuntimeError(
            "Keycloak refuse encore l'origine de la console d'administration "
            f"(HTTP {status_code}, origine attendue : {origin})."
        )
    if status_code != 400:
        raise RuntimeError(
            "Le token endpoint n'a pas atteint la validation OAuth attendue pour "
            f"le code volontairement invalide (HTTP {status_code})."
        )
    try:
        token_error = json.loads(body)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Le token endpoint a retourné une réponse non JSON pour le code invalide."
        ) from error
    if token_error.get("error") != "invalid_grant":
        raise RuntimeError(
            "Le token endpoint n'a pas retourné invalid_grant après validation de "
            f"l'origine : {token_error!r}."
        )

    print(
        "Origine de security-admin-console acceptée ; Keycloak atteint le contrôle "
        f"OAuth du code invalide : {origin}."
    )


def get_client_protocol_mappers(
    keycloak_url: str,
    admin_token: str,
) -> list[dict[str, Any]]:
    """Lire les protocol mappers réellement attachés au client pme-web."""
    clients_body = require_admin_success(
        admin_request(keycloak_url, admin_token, "clients?clientId=pme-web"),
        {200},
        "lecture du client pme-web",
    )
    clients = json.loads(clients_body)
    client = next(
        (item for item in clients if item.get("clientId") == CLIENT_ID),
        None,
    )
    if not isinstance(client, dict) or not isinstance(client.get("id"), str):
        raise RuntimeError("Le client pme-web est introuvable dans le realm.")

    mappers_body = require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            f"clients/{client['id']}/protocol-mappers/models",
        ),
        {200},
        "lecture des protocol mappers de pme-web",
    )
    mappers = json.loads(mappers_body)
    if not isinstance(mappers, list) or not all(isinstance(item, dict) for item in mappers):
        raise RuntimeError("La liste des protocol mappers de pme-web est invalide.")
    return mappers


def require_client_protocol_mappers(
    mappers: list[dict[str, Any]],
) -> None:
    """Vérifier la présence des mappers dédiés exigés par l'API."""
    expected = {
        "oidc-sub-mapper",
        "oidc-usermodel-property-mapper",
        "oidc-usermodel-realm-role-mapper",
    }
    present = {
        mapper.get("protocolMapper")
        for mapper in mappers
        if isinstance(mapper.get("protocolMapper"), str)
    }
    print(f"Protocol mappers Keycloak présents : {sorted(present)}")
    missing = expected - present
    if missing:
        raise RuntimeError(
            f"Protocol mappers OIDC obligatoires manquants sur pme-web : {sorted(missing)}"
        )


def require_customer_role_mapping(
    keycloak_url: str,
    admin_token: str,
    user_id: str,
) -> None:
    """Vérifier que le compte éphémère possède réellement le rôle customer."""
    roles_body = require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            f"users/{user_id}/role-mappings/realm",
        ),
        {200},
        "vérification du rôle customer affecté au compte de test",
    )
    roles = json.loads(roles_body)
    role_names = {
        role["name"]
        for role in roles
        if isinstance(role, dict) and isinstance(role.get("name"), str)
    }
    print(f"Rôles Keycloak affectés au compte de test : {sorted(role_names)}")
    if "customer" not in role_names:
        raise RuntimeError("Keycloak n'a pas affecté le rôle customer au compte de test.")


def create_test_user(
    keycloak_url: str,
    admin_token: str,
    username: str,
    password: str,
) -> str:
    """Créer un compte éphémère et lui attribuer le rôle customer."""
    user_data = {
        "username": username,
        "firstName": "PME",
        "lastName": "Integration Test",
        "email": f"{username}@example.test",
        "emailVerified": True,
        "enabled": True,
        "requiredActions": [],
    }
    result = admin_request(
        keycloak_url,
        admin_token,
        "users",
        data=user_data,
        method="POST",
    )
    _body = require_admin_success(result, {201}, "création de l'utilisateur")
    location = result[1].get("Location")
    if not location:
        raise RuntimeError("Keycloak n'a pas retourné l'URL du nouvel utilisateur.")
    user_id = urlsplit(location).path.rstrip("/").rsplit("/", 1)[-1]
    if not user_id:
        raise RuntimeError("Impossible de retrouver l'identifiant du compte de test.")

    require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            f"users/{user_id}/reset-password",
            data={"type": "password", "value": password, "temporary": False},
            method="PUT",
        ),
        {204},
        "définition du mot de passe temporaire",
    )

    role_status, _role_headers, role_body = admin_request(
        keycloak_url,
        admin_token,
        "roles/customer",
    )
    require_admin_success(
        (role_status, _role_headers, role_body),
        {200},
        "lecture du rôle customer",
    )
    role = json.loads(role_body)
    require_admin_success(
        admin_request(
            keycloak_url,
            admin_token,
            f"users/{user_id}/role-mappings/realm",
            data=[{"id": role["id"], "name": "customer"}],
            method="POST",
        ),
        {204},
        "attribution du rôle customer",
    )
    return user_id


def extract_login_form(html: str, login_url: str) -> tuple[str, dict[str, str]]:
    """Trouver le formulaire Keycloak et ses éventuels champs cachés."""
    parser = LoginFormParser()
    parser.feed(html)

    for form in parser.forms:
        fields: dict[str, str] = {}
        for field in form["inputs"]:
            name = field.get("name")
            field_type = (field.get("type") or "text").lower()
            if name and (field_type == "hidden" or name in {"username", "password"}):
                fields[name] = field.get("value") or ""
        if {"username", "password"}.issubset(fields):
            action = urljoin(login_url, form["action"])
            return action, fields

    raise RuntimeError("Le formulaire de connexion Keycloak est introuvable.")


def authorize_with_pkce(
    authorization_endpoint: str,
    token_endpoint: str,
    username: str,
    password: str,
) -> str:
    """Simuler le navigateur pour le flux Authorization Code avec PKCE S256."""
    verifier = secrets.token_urlsafe(64)
    challenge = (
        base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest())
        .rstrip(b"=")
        .decode("ascii")
    )
    expected_state = secrets.token_urlsafe(24)
    query = urlencode(
        {
            "client_id": CLIENT_ID,
            "redirect_uri": REDIRECT_URI,
            "response_type": "code",
            "scope": "openid",
            "state": expected_state,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    authorization_url = f"{authorization_endpoint}?{query}"

    with httpx.Client(
        timeout=TIMEOUT_SECONDS,
        follow_redirects=True,
        trust_env=False,
    ) as browser:
        authorization_response = browser.get(authorization_url)
        if authorization_response.status_code != 200:
            location = authorization_response.headers.get("Location", "aucune")
            raise RuntimeError(
                "Keycloak n'a pas affiché la page de connexion "
                f"(HTTP {authorization_response.status_code}, Location: {location})."
            )

        # Keycloak marque certains cookies de session Secure. Les navigateurs
        # acceptent les cookies Secure sur localhost, mais le CookieJar utilisé
        # par httpx ne reproduit pas cette exception pour une URL HTTP loopback.
        # On assouplit donc uniquement cet attribut pour les cookies localhost
        # du test d'intégration, jamais pour un domaine distant.
        for cookie in browser.cookies.jar:
            if cookie.domain.lstrip(".") in {"localhost", "localhost.local"}:
                cookie.secure = False

        login_page_url = str(authorization_response.url)
        login_action, fields = extract_login_form(
            authorization_response.text,
            login_page_url,
        )
        fields["username"] = username
        fields["password"] = password

        origin_parts = urlsplit(login_page_url)
        origin = f"{origin_parts.scheme}://{origin_parts.netloc}"
        login_response = browser.post(
            login_action,
            data=fields,
            headers={
                "Origin": origin,
                "Referer": login_page_url,
            },
            follow_redirects=False,
        )

        if login_response.status_code not in {302, 303}:
            error_parser = VisibleTextParser()
            error_parser.feed(login_response.text)
            error_text = " ".join(error_parser.parts)[:600]
            raise RuntimeError(
                "Keycloak a refusé la connexion ou n'a pas redirigé vers le callback "
                f"(HTTP {login_response.status_code}, action: {login_action}). "
                f"Message affiché : {error_text or 'aucun message textuel'}"
            )

        login_headers = login_response.headers

    callback_location = login_headers.get("Location")
    if not callback_location:
        raise RuntimeError("Keycloak n'a pas retourné l'URL de callback OAuth.")
    callback_url = urljoin(login_action, callback_location)
    callback_query = parse_qs(urlsplit(callback_url).query)
    returned_state = callback_query.get("state", [None])[0]
    authorization_code = callback_query.get("code", [None])[0]
    if returned_state != expected_state:
        callback_parts = urlsplit(callback_url)
        raise RuntimeError(
            "Le paramètre state du flux OAuth ne correspond pas : "
            f"attendu={expected_state!r}, reçu={returned_state!r}, "
            f"callback={callback_parts.scheme}://{callback_parts.netloc}{callback_parts.path}, "
            f"paramètres={sorted(callback_query)}."
        )
    if not authorization_code:
        oauth_error = callback_query.get("error", ["inconnu"])[0]
        raise RuntimeError(f"Keycloak n'a pas fourni de code d'autorisation : {oauth_error}.")

    token_payload = request_json(
        token_endpoint,
        data=encode_form(
            {
                "grant_type": "authorization_code",
                "client_id": CLIENT_ID,
                "code": authorization_code,
                "redirect_uri": REDIRECT_URI,
                "code_verifier": verifier,
            }
        ),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    access_token = token_payload.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise RuntimeError("L'échange du code PKCE n'a pas fourni de jeton d'accès.")
    if token_payload.get("token_type", "").lower() != "bearer":
        raise RuntimeError("Keycloak a retourné un type de jeton inattendu.")
    return access_token


def verify_concurrent_order_reservation(api_url: str, access_token: str) -> None:
    """Vérifier sur PostgreSQL que deux commandes concurrentes ne vendent pas le même stock."""
    stores = request_json(f"{api_url}/stores")
    products = request_json(f"{api_url}/products")
    store = next((item for item in stores if item.get("code") == "DEMO-PARIS"), None)
    product = next((item for item in products if item.get("sku") == "PME-DEMO-001"), None)
    if not isinstance(store, dict) or not isinstance(product, dict):
        raise RuntimeError("Les données nécessaires au test de commande sont absentes.")

    store_id = store["id"]
    product_id = product["id"]
    availability_url = f"{api_url}/stores/{store_id}/products/{product_id}/availability"
    initial_stock = request_json(availability_url)["quantity"]
    requested_quantity = 5
    if initial_stock != 8:
        raise RuntimeError(
            f"Le stock initial du scénario concurrent est inattendu : {initial_stock} au lieu de 8."
        )

    payload = json.dumps(
        {
            "store_id": store_id,
            "items": [{"product_id": product_id, "quantity": requested_quantity}],
        }
    ).encode("utf-8")
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }

    def submit_order() -> tuple[int, Message, bytes]:
        return request_response(
            f"{api_url}/orders",
            data=payload,
            headers=headers,
            method="POST",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _index: submit_order(), range(2)))

    status_codes = sorted(result[0] for result in results)
    if status_codes != [201, 409]:
        descriptions = [
            (status_code, body.decode("utf-8", errors="replace")[:300])
            for status_code, _headers, body in results
        ]
        raise RuntimeError(
            "Le scénario de commandes concurrentes devait produire une réussite "
            f"et un conflit (HTTP 201 et 409). Résultats : {descriptions!r}"
        )

    created_response = next(result for result in results if result[0] == 201)
    created_order = json.loads(created_response[2])
    if created_order.get("status") != "PENDING_PAYMENT":
        raise RuntimeError("Le statut de la commande de démonstration est inattendu.")

    remaining_stock = request_json(availability_url)["quantity"]
    expected_stock = initial_stock - requested_quantity
    if remaining_stock != expected_stock:
        raise RuntimeError(
            f"Le stock restant devrait être {expected_stock}, reçu {remaining_stock}."
        )

    history = request_json(
        f"{api_url}/orders",
        headers={"Authorization": f"Bearer {access_token}"},
    )
    if len(history) != 1 or history[0].get("id") != created_order.get("id"):
        raise RuntimeError("L'historique ne contient pas uniquement la commande créée.")

    print("Deux commandes concurrentes : une seule réservation acceptée (HTTP 201/409).")
    print("Le stock PostgreSQL n'est pas négatif et l'historique client est cohérent.")


def main() -> None:
    keycloak_url = os.environ.get(
        "KEYCLOAK_PUBLIC_URL",
        "http://localhost:8081",
    ).rstrip("/")
    api_url = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    admin_username = os.environ.get("KEYCLOAK_ADMIN_USERNAME", "admin")
    admin_password = os.environ.get("KEYCLOAK_ADMIN_PASSWORD")
    if not admin_password:
        raise RuntimeError("La variable KEYCLOAK_ADMIN_PASSWORD est obligatoire.")

    discovery = request_json(f"{keycloak_url}/realms/{REALM}/.well-known/openid-configuration")
    expected_issuer = f"{keycloak_url}/realms/{REALM}"
    if discovery.get("issuer") != expected_issuer:
        raise RuntimeError(f"Émetteur OIDC inattendu : {discovery.get('issuer')!r}.")

    authorization_endpoint = discovery.get("authorization_endpoint")
    token_endpoint = discovery.get("token_endpoint")
    if not isinstance(authorization_endpoint, str) or not isinstance(token_endpoint, str):
        raise RuntimeError("Le document de découverte ne fournit pas les endpoints OIDC.")

    admin_token = create_admin_token(keycloak_url, admin_username, admin_password)
    require_admin_console_origin(keycloak_url, admin_token)
    default_scopes = get_default_client_scopes(keycloak_url, admin_token)
    print(f"Scopes par défaut réellement attachés à pme-web : {sorted(default_scopes)}")
    require_client_redirect_configuration(keycloak_url, admin_token)
    if "pme-api" not in default_scopes:
        raise RuntimeError("Le scope pme-api n'est pas attaché par défaut à pme-web.")
    client_mappers = get_client_protocol_mappers(keycloak_url, admin_token)
    require_client_protocol_mappers(client_mappers)

    username = f"pme-e2e-{secrets.token_hex(6)}"
    password = secrets.token_urlsafe(32)
    user_id: str | None = None

    try:
        user_id = create_test_user(
            keycloak_url,
            admin_token,
            username,
            password,
        )
        require_customer_role_mapping(keycloak_url, admin_token, user_id)

        anonymous_status, _headers, _body = request_response(f"{api_url}/auth/me")
        if anonymous_status != 401:
            raise RuntimeError(
                f"Une requête anonyme devait recevoir HTTP 401, reçu {anonymous_status}."
            )

        access_token = authorize_with_pkce(
            authorization_endpoint,
            token_endpoint,
            username,
            password,
        )
        authenticated_status, _headers, authenticated_body = request_response(
            f"{api_url}/auth/me",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        if authenticated_status != 200:
            message = authenticated_body.decode("utf-8", errors="replace")[:500]
            claims = decode_unverified_claims(access_token)
            diagnostic = {
                "sub_present": bool(claims.get("sub")),
                "iss": claims.get("iss"),
                "aud": claims.get("aud"),
                "azp": claims.get("azp"),
                "scope": claims.get("scope"),
                "exp": claims.get("exp"),
                "iat": claims.get("iat"),
                "realm_roles": (
                    claims.get("realm_access", {}).get("roles")
                    if isinstance(claims.get("realm_access"), dict)
                    else None
                ),
            }
            raise RuntimeError(
                f"L'API a refusé le jeton Keycloak (HTTP {authenticated_status}): {message} "
                f"Claims JWT non vérifiés={diagnostic!r}; "
                f"issuer attendu={expected_issuer!r}; audience attendue='pme-api'."
            )

        identity = json.loads(authenticated_body)
        if identity.get("subject") != user_id:
            raise RuntimeError("Le claim sub ne correspond pas à l'utilisateur Keycloak.")
        if identity.get("username") != username:
            raise RuntimeError("L'API n'a pas retourné le nom d'utilisateur attendu.")
        if "customer" not in identity.get("roles", []):
            raise RuntimeError("Le rôle customer est absent du jeton vérifié par l'API.")

        print("Connexion Keycloak Authorization Code + PKCE (S256) : OK.")
        print("Échange du code et validation JWT via les JWKS : OK.")
        print("GET /auth/me : utilisateur reconnu avec le rôle customer.")
        print("GET /auth/me sans jeton : HTTP 401 comme attendu.")
        verify_concurrent_order_reservation(api_url, access_token)
    finally:
        if user_id:
            cleanup = admin_request(
                keycloak_url,
                admin_token,
                f"users/{user_id}",
                method="DELETE",
            )
            if cleanup[0] != 204:
                print(
                    "AVERTISSEMENT : le compte Keycloak temporaire n'a pas pu "
                    f"être supprimé (HTTP {cleanup[0]})."
                )
            else:
                print("Compte utilisateur de test supprimé.")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        raise SystemExit(f"Échec du test Keycloak E2E : {error}") from error
