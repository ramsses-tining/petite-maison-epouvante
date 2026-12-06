#!/usr/bin/env python3
"""Générer du trafic API de lecture et vérifier sa collecte par Prometheus."""

from __future__ import annotations

import json
import os
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


def read_json(url: str) -> dict | list:
    """Lire une réponse JSON HTTP 200."""
    request = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=15) as response:
            return json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError) as error:
        raise RuntimeError(f"Lecture HTTP impossible sur {url}: {error}") from error


def expect_status(url: str, expected_status: int) -> None:
    """Vérifier le statut d'une route sans conserver de données de réponse."""
    request = Request(url, headers={"Accept": "application/json"})
    try:
        with urlopen(request, timeout=15) as response:
            status = response.status
    except HTTPError as error:
        status = error.code
    except (URLError, TimeoutError) as error:
        raise RuntimeError(f"Route API injoignable ({url}): {error}") from error

    if status != expected_status:
        raise RuntimeError(
            f"{url} devait répondre HTTP {expected_status}, reçu HTTP {status}."
        )


def metric_total(payload: dict) -> float:
    """Additionner les séries renvoyées par une requête Prometheus instantanée."""
    if payload.get("status") != "success":
        raise RuntimeError("Prometheus n'a pas accepté la requête de métrique.")

    rows = payload.get("data", {}).get("result", [])
    return sum(
        float(row["value"][1])
        for row in rows
        if isinstance(row, dict) and row.get("value")
    )


def read_metric(prometheus_url: str, expression: str) -> float:
    """Interroger l'API Prometheus et agréger les séries."""
    query = urlencode({"query": expression})
    payload = read_json(f"{prometheus_url}/api/v1/query?{query}")
    if not isinstance(payload, dict):
        raise RuntimeError("Prometheus a retourné un résultat inattendu.")
    return metric_total(payload)


def availability_path(store_id: str, product_id: str) -> str:
    """Construire le chemin de lecture de la disponibilité d'un article."""
    return (
        f"/stores/{quote(str(store_id), safe='')}"
        f"/products/{quote(str(product_id), safe='')}/availability"
    )


def generate_demo_traffic(api_url: str, rounds: int) -> tuple[int, int]:
    """Effectuer des lectures de catalogue et des refus anonymes réels."""
    products = read_json(f"{api_url}/products?limit=100")
    stores = read_json(f"{api_url}/stores?limit=100")
    if not isinstance(products, list) or not products:
        raise RuntimeError("Le catalogue API est vide ou dans un format inattendu.")
    if not isinstance(stores, list) or not stores:
        raise RuntimeError("Aucune boutique API n'est disponible.")

    availability_requests = 0
    denials = 0
    for _ in range(rounds):
        read_json(f"{api_url}/products?limit=100")
        read_json(f"{api_url}/stores?limit=100")
        for store in stores:
            store_id = store.get("id")
            if not store_id:
                raise RuntimeError("Une boutique ne contient pas d'identifiant.")
            for product in products:
                product_id = product.get("id")
                if not product_id:
                    raise RuntimeError("Un produit ne contient pas d'identifiant.")
                path = availability_path(store_id, product_id)
                read_json(f"{api_url}{path}")
                availability_requests += 1

        expect_status(f"{api_url}/auth/me", 401)
        expect_status(f"{api_url}/admin/products?limit=100", 401)
        denials += 2

    return availability_requests, denials


def main() -> int:
    """Créer les requêtes et attendre leur apparition dans les métriques."""
    api_url = os.environ.get("API_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
    prometheus_url = os.environ.get(
        "PROMETHEUS_URL", "http://127.0.0.1:9090"
    ).rstrip("/")
    rounds = int(os.environ.get("PME_OBSERVABILITY_DEMO_ROUNDS", "5"))
    wait_seconds = int(os.environ.get("PME_OBSERVABILITY_DEMO_WAIT_SECONDS", "75"))
    if rounds < 1 or rounds > 20:
        raise RuntimeError("PME_OBSERVABILITY_DEMO_ROUNDS doit être compris entre 1 et 20.")

    success_query = (
        'sum(http_requests_total{job="fastapi",status=~"2.."}) or vector(0)'
    )
    denial_query = 'sum(http_requests_total{job="fastapi",status="401"}) or vector(0)'
    success_before = read_metric(prometheus_url, success_query)
    denials_before = read_metric(prometheus_url, denial_query)

    availability_requests, denials = generate_demo_traffic(api_url, rounds)
    deadline = time.monotonic() + wait_seconds

    while time.monotonic() < deadline:
        success_after = read_metric(prometheus_url, success_query)
        denials_after = read_metric(prometheus_url, denial_query)
        if success_after > success_before and denials_after >= denials_before + denials:
            print(
                "Scénario API observé par Prometheus : "
                f"{rounds} cycles, {availability_requests} lectures de disponibilité, "
                f"{denials} refus HTTP 401."
            )
            return 0
        time.sleep(3)

    raise RuntimeError(
        "Les compteurs Prometheus n'ont pas reflété tout le scénario dans le délai. "
        f"Succès HTTP {success_before:g}->{success_after:g}, "
        f"refus 401 {denials_before:g}->{denials_after:g}. "
        "Vérifier la cible fastapi et l'intervalle de scrape."
    )


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        raise SystemExit(f"Échec du scénario de données observabilité : {error}") from error
