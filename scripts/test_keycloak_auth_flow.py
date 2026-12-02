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
from email.message import Message
from html.parser import HTMLParser
from http.cookiejar import CookieJar
from typing import Any
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit
from urllib.request import (
    HTTPCookieProcessor,
    HTTPRedirectHandler,
    Request,
    build_opener,
    urlopen,
)

TIMEOUT_SECONDS = 20
REALM = "pme"
CLIENT_ID = "pme-web"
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


class StopAtOAuthCallbackHandler(HTTPRedirectHandler):
    """Suivre Keycloak mais s'arrêter sur la redirection OAuth finale."""

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Message,
        new_url: str,
    ) -> Request | None:
        target = urlsplit(new_url)
        callback = urlsplit(REDIRECT_URI)
        if (target.scheme, target.netloc, target.path) == (
            callback.scheme,
            callback.netloc,
            callback.path,
        ):
            return None
        return super().redirect_request(req, fp, code, msg, headers, new_url)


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


def request_response_with_url(
    url: str,
    *,
    opener: Any,
) -> tuple[int, Message, bytes, str]:
    """Lire la réponse finale après redirections et conserver son URL effective."""
    request = Request(url)
    try:
        response = opener.open(request, timeout=TIMEOUT_SECONDS)
        with response:
            return response.status, response.headers, response.read(), response.geturl()
    except HTTPError as error:
        return error.code, error.headers, error.read(), error.geturl()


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
    data: dict[str, Any] | None = None,
    method: str = "GET",
) -> tuple[int, Message, bytes]:
    """Appeler l'API d'administration du realm PME."""
    body = json.dumps(data).encode("utf-8") if data is not None else None
    headers = {"Authorization": f"Bearer {admin_token}"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    return request_response(
        f"{keycloak_url}/admin/realms/{REALM}/{path.lstrip('/')}",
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


def create_test_user(
    keycloak_url: str,
    admin_token: str,
    username: str,
    password: str,
) -> str:
    """Créer un compte éphémère et lui attribuer le rôle customer."""
    user_data = {
        "username": username,
        "email": f"{username}@example.test",
        "emailVerified": True,
        "enabled": True,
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

    browser = build_opener(
        HTTPCookieProcessor(CookieJar()),
        StopAtOAuthCallbackHandler(),
    )
    status_code, response_headers, login_page, login_page_url = request_response_with_url(
        authorization_url,
        opener=browser,
    )
    if status_code != 200:
        location = response_headers.get("Location", "aucune")
        body_excerpt = login_page.decode("utf-8", errors="replace")[:300]
        raise RuntimeError(
            f"Keycloak n'a pas affiché la page de connexion (HTTP {status_code}, "
            f"Location: {location}). Réponse: {body_excerpt}"
        )

    login_html = login_page.decode("utf-8", errors="replace")
    login_action, fields = extract_login_form(login_html, login_page_url)
    fields["username"] = username
    fields["password"] = password
    login_status, login_headers, login_response = request_response(
        login_action,
        data=encode_form(fields),
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Origin": f"{urlsplit(login_page_url).scheme}://{urlsplit(login_page_url).netloc}",
            "Referer": login_page_url,
        },
        method="POST",
        opener=browser,
    )
    if login_status not in {302, 303}:
        error_parser = VisibleTextParser()
        error_parser.feed(login_response.decode("utf-8", errors="replace"))
        error_text = " ".join(error_parser.parts)[:600]
        raise RuntimeError(
            "Keycloak a refusé la connexion ou n'a pas redirigé vers le callback "
            f"(HTTP {login_status}, action: {login_action}). "
            f"Message affiché : {error_text or 'aucun message textuel'}"
        )

    callback_location = login_headers.get("Location")
    if not callback_location:
        raise RuntimeError("Keycloak n'a pas retourné l'URL de callback OAuth.")
    callback_url = urljoin(login_action, callback_location)
    callback_query = parse_qs(urlsplit(callback_url).query)
    returned_state = callback_query.get("state", [None])[0]
    authorization_code = callback_query.get("code", [None])[0]
    if returned_state != expected_state:
        raise RuntimeError("Le paramètre state du flux OAuth ne correspond pas.")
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
            raise RuntimeError(
                f"L'API a refusé le jeton Keycloak (HTTP {authenticated_status}): {message}"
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
