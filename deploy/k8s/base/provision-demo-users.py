#!/usr/bin/env python3
"""Crée des comptes de démonstration locaux dans le realm Keycloak PME."""

from __future__ import annotations

import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, quote
from urllib.request import Request, urlopen

INTERNAL_URL = os.environ.get("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080").rstrip("/")
MANAGEMENT_URL = os.environ.get(
    "KEYCLOAK_MANAGEMENT_URL", "http://keycloak:9000"
).rstrip("/")
REALM = "pme"
TIMEOUT_SECONDS = 10
READY_TIMEOUT_SECONDS = 180


def request(
    path: str,
    *,
    method: str = "GET",
    token: str | None = None,
    payload: dict[str, object] | list[dict[str, object]] | None = None,
    form: dict[str, str] | None = None,
    expected_status: tuple[int, ...] = (200,),
) -> tuple[dict[str, str], bytes]:
    """Appeler l'API Keycloak sans journaliser les identifiants."""
    headers = {"Accept": "application/json"}
    body: bytes | None = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif form is not None:
        body = urlencode(form).encode("utf-8")
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if token:
        headers["Authorization"] = f"Bearer {token}"

    req = Request(f"{INTERNAL_URL}{path}", data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=TIMEOUT_SECONDS) as response:
            status = response.status
            response_headers = dict(response.headers.items())
            response_body = response.read()
    except HTTPError as error:
        status = error.code
        response_headers = dict(error.headers.items())
        response_body = error.read()

    if status not in expected_status:
        raise RuntimeError(f"Keycloak API: {method} {path} a répondu HTTP {status}.")
    return response_headers, response_body


def request_json(path: str, **kwargs: object) -> object:
    _headers, body = request(path, **kwargs)
    return json.loads(body) if body else {}


def wait_for_keycloak() -> None:
    """Attendre l'interface de management puis le realm importé."""
    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    last_status = "aucune réponse"
    while time.monotonic() < deadline:
        try:
            with urlopen(
                f"{MANAGEMENT_URL}/health/ready", timeout=TIMEOUT_SECONDS
            ) as response:
                if response.status == 200:
                    break
                last_status = f"HTTP {response.status}"
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            last_status = str(error)
        time.sleep(2)
    else:
        raise RuntimeError(f"Keycloak non prêt après {READY_TIMEOUT_SECONDS}s ({last_status}).")

    deadline = time.monotonic() + READY_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            with urlopen(
                f"{INTERNAL_URL}/realms/{REALM}/.well-known/openid-configuration",
                timeout=TIMEOUT_SECONDS,
            ) as response:
                if response.status == 200:
                    return
                last_status = f"HTTP {response.status}"
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            last_status = str(error)
        time.sleep(2)
    raise RuntimeError(f"Le realm {REALM} n'est pas disponible ({last_status}).")


def admin_token() -> str:
    payload = request_json(
        "/realms/master/protocol/openid-connect/token",
        method="POST",
        form={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": os.environ["KEYCLOAK_ADMIN_USERNAME"],
            "password": os.environ["KEYCLOAK_ADMIN_PASSWORD"],
        },
    )
    token = payload.get("access_token") if isinstance(payload, dict) else None
    if not isinstance(token, str) or not token:
        raise RuntimeError("Keycloak n'a pas fourni de jeton d'administration.")
    return token


def find_user(token: str, username: str) -> dict[str, object] | None:
    query = urlencode({"username": username, "exact": "true"})
    users = request_json(
        f"/admin/realms/{REALM}/users?{query}",
        token=token,
    )
    if not isinstance(users, list):
        raise RuntimeError("Réponse inattendue lors de la recherche d'un compte Keycloak.")
    return next(
        (
            user
            for user in users
            if isinstance(user, dict) and user.get("username") == username
        ),
        None,
    )


def ensure_role(token: str, user_id: str, role_name: str) -> None:
    role = request_json(
        f"/admin/realms/{REALM}/roles/{quote(role_name, safe='')}",
        token=token,
    )
    current = request_json(
        f"/admin/realms/{REALM}/users/{quote(user_id, safe='')}/role-mappings/realm",
        token=token,
    )
    if not isinstance(role, dict) or not isinstance(current, list):
        raise RuntimeError(f"Réponse Keycloak invalide pour le rôle {role_name}.")
    if any(
        isinstance(item, dict) and item.get("name") == role_name
        for item in current
    ):
        return
    request(
        f"/admin/realms/{REALM}/users/{quote(user_id, safe='')}/role-mappings/realm",
        method="POST",
        token=token,
        payload=[role],
        expected_status=(204,),
    )


def provision_user(
    token: str,
    *,
    username: str,
    password: str,
    email: str,
    roles: tuple[str, ...],
) -> None:
    user = find_user(token, username)
    if user is None:
        request(
            f"/admin/realms/{REALM}/users",
            method="POST",
            token=token,
            payload={
                "username": username,
                "email": email,
                "enabled": True,
                "emailVerified": True,
            },
            expected_status=(201,),
        )
        user = find_user(token, username)

    if not isinstance(user, dict) or not isinstance(user.get("id"), str):
        raise RuntimeError(f"Impossible de créer ou retrouver le compte {username}.")
    user_id = user["id"]
    if user.get("enabled") is not True:
        request(
            f"/admin/realms/{REALM}/users/{quote(user_id, safe='')}",
            method="PUT",
            token=token,
            payload={"enabled": True},
            expected_status=(204,),
        )

    # Keep the credentials aligned with the local mode-0600 secret file.
    request(
        f"/admin/realms/{REALM}/users/{quote(user_id, safe='')}/reset-password",
        method="PUT",
        token=token,
        payload={"type": "password", "value": password, "temporary": False},
        expected_status=(204,),
    )
    for role_name in roles:
        ensure_role(token, user_id, role_name)
    print(f"Compte de démonstration prêt : {username} ({', '.join(roles)}).")


def main() -> int:
    try:
        wait_for_keycloak()
        token = admin_token()
        provision_user(
            token,
            username=os.environ.get("PME_CUSTOMER_USERNAME", "client-demo"),
            password=os.environ["PME_CUSTOMER_PASSWORD"],
            email="client-demo@example.test",
            roles=("customer",),
        )
        provision_user(
            token,
            username=os.environ.get("PME_ADMIN_USERNAME", "admin-demo"),
            password=os.environ["PME_ADMIN_PASSWORD"],
            email="admin-demo@example.test",
            roles=("customer", "admin"),
        )
    except KeyError as error:
        print(
            f"Variable d'environnement obligatoire absente : {error.args[0]}.",
            file=sys.stderr,
        )
        return 1
    except (RuntimeError, ValueError, URLError, TimeoutError, OSError) as error:
        print(f"Échec du provisionnement des comptes PME : {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
