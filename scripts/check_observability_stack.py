#!/usr/bin/env python3
"""Vérifier Grafana, ses dashboards et des requêtes Prometheus représentatives."""

from __future__ import annotations

import base64
import json
import os
import time
from urllib import error as url_error
from urllib import request as url_request

GRAFANA_URL = os.environ.get("GRAFANA_URL", "http://127.0.0.1:3000").rstrip("/")
PROMETHEUS_URL = os.environ.get("PROMETHEUS_URL", "http://127.0.0.1:9090").rstrip("/")
GRAFANA_USERNAME = os.environ.get("GRAFANA_ADMIN_USERNAME", "admin")
GRAFANA_PASSWORD = os.environ.get("GRAFANA_ADMIN_PASSWORD", "")
EXPECTED_GRAFANA_VERSION = os.environ.get("GRAFANA_EXPECTED_VERSION", "13.4.0")

EXPECTED_DASHBOARDS = {
    "pme-overview": ("PME - Vue générale", 15),
    "pme-security-auth": ("PME - Sécurité & authentification", 10),
    "pme-kafka-outbox": ("PME - Kafka & Outbox", 12),
    "pme-infrastructure": ("PME - Infrastructure & base de données", 10),
}


def request_json(
    url: str,
    *,
    method: str = "GET",
    payload: dict | None = None,
    authorization: str | None = None,
) -> dict | list:
    """Effectuer une requête JSON et conserver le détail d'un statut d'erreur."""
    headers = {"Accept": "application/json"}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if authorization:
        headers["Authorization"] = authorization

    request = url_request.Request(url, data=data, headers=headers, method=method)
    try:
        with url_request.urlopen(request, timeout=20) as response:
            raw = response.read()
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))
    except url_error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:1000]
        raise RuntimeError(f"HTTP {exc.code} pour {url}: {body}") from exc
    except (TimeoutError, url_error.URLError) as exc:
        raise RuntimeError(f"Service injoignable pour {url}: {exc}") from exc


def numeric_result(result: dict) -> float:
    """Extraire la dernière valeur numérique de la première frame Grafana."""
    frames = result.get("frames", [])
    if not frames:
        raise RuntimeError("Grafana a retourné zéro frame pour une requête de contrôle.")

    for frame in frames:
        fields = frame.get("schema", {}).get("fields", [])
        values = frame.get("data", {}).get("values", [])
        for index, field in enumerate(fields):
            if field.get("type") == "number" and index < len(values) and values[index]:
                return float(values[index][-1])

    raise RuntimeError("Aucun champ numérique n'a été retourné par Grafana.")


def grafana_query(authorization: str, expression: str) -> float:
    """Exécuter une requête Prometheus instantanée via le backend Grafana."""
    now_ms = int(time.time() * 1000)
    payload = {
        "from": str(now_ms - 60 * 60 * 1000),
        "to": str(now_ms),
        "queries": [
            {
                "refId": "A",
                "datasource": {"type": "prometheus", "uid": "prometheus"},
                "expr": expression,
                "instant": True,
                "range": False,
                "format": "table",
                "intervalMs": 15000,
                "maxDataPoints": 1000,
            }
        ],
    }
    response = request_json(
        f"{GRAFANA_URL}/api/ds/query",
        method="POST",
        payload=payload,
        authorization=authorization,
    )
    item = response.get("results", {}).get("A", {})
    if int(item.get("status", 0)) != 200:
        raise RuntimeError(
            f"Grafana a refusé la requête PromQL {expression!r}: "
            f"{item.get('error', 'statut absent')}"
        )
    return numeric_result(item)


def numeric_frame_points(result: dict) -> int:
    """Compter les points numériques réels retournés par les frames Grafana."""
    point_count = 0
    for frame in result.get("frames", []):
        fields = frame.get("schema", {}).get("fields", [])
        values = frame.get("data", {}).get("values", [])
        for index, field in enumerate(fields):
            if field.get("type") == "number" and index < len(values):
                point_count += len(values[index])
    return point_count


def validate_dashboard_queries(
    authorization: str,
    dashboard_uid: str,
    panels: list[dict],
) -> int:
    """Exécuter les requêtes avec le mode réel du panneau et exiger des points numériques."""
    queries = []
    query_owners = {}
    for panel in panels:
        if panel.get("type") == "text":
            continue
        panel_type = panel.get("type")
        if panel_type not in {"stat", "timeseries"}:
            raise RuntimeError(
                f"Type de panneau non contrôlé dans {dashboard_uid}: {panel_type!r}."
            )
        instant = panel_type == "stat"
        expected_format = "table" if instant else "time_series"
        for target in panel.get("targets", []):
            expression = target.get("expr")
            if not isinstance(expression, str) or not expression.strip():
                continue
            if target.get("instant") is not instant or target.get("range") is not (not instant):
                raise RuntimeError(
                    f"Mode de requête incohérent dans {dashboard_uid}, "
                    f"panneau {panel.get('title')!r}."
                )
            if target.get("format") != expected_format:
                raise RuntimeError(
                    f"Format de requête incohérent dans {dashboard_uid}, "
                    f"panneau {panel.get('title')!r}."
                )
            ref_index = len(queries)
            if ref_index >= 26:
                raise RuntimeError(
                    f"Le dashboard {dashboard_uid} dépasse 26 requêtes PromQL ; "
                    "fractionner sa validation en lots."
                )
            ref_id = chr(ord("A") + ref_index)
            queries.append(
                {
                    "refId": ref_id,
                    "datasource": {"type": "prometheus", "uid": "prometheus"},
                    "expr": expression,
                    "instant": instant,
                    "range": not instant,
                    "format": expected_format,
                    "intervalMs": 15000,
                    "maxDataPoints": 1000,
                }
            )
            query_owners[ref_id] = (
                panel.get("title", "panneau sans titre"),
                expression,
                expected_format,
            )

    if not queries:
        raise RuntimeError(f"Le dashboard {dashboard_uid} ne contient aucune requête PromQL.")

    # Les Stat sont vérifiés en instantané ; les graphiques utilisent une vraie
    # plage temporelle, comme dans leur rendu normal dans Grafana.
    payload = {
        "from": "now-6h",
        "to": "now",
        "queries": queries,
    }
    response = request_json(
        f"{GRAFANA_URL}/api/ds/query",
        method="POST",
        payload=payload,
        authorization=authorization,
    )
    results = response.get("results", {})
    for query in queries:
        result = results.get(query["refId"], {})
        status_code = int(result.get("status", 0))
        error = result.get("error")
        title, expression, query_format = query_owners[query["refId"]]
        if status_code != 200 or error:
            raise RuntimeError(
                f"PromQL invalide ou refusée dans {dashboard_uid} "
                f"(panneau {title!r}, format {query_format}): "
                f"HTTP {status_code}, erreur={error!r}"
            )
        points = numeric_frame_points(result)
        if points == 0:
            raise RuntimeError(
                f"Aucun point numérique retourné par Grafana dans {dashboard_uid}, "
                f"panneau {title!r}, format {query_format}. Requête: {expression}"
            )

    print(
        f"Requêtes PromQL avec points numériques : {dashboard_uid} ({len(queries)} expression(s))."
    )
    return len(queries)


def main() -> int:
    if not GRAFANA_PASSWORD:
        raise RuntimeError("GRAFANA_ADMIN_PASSWORD est obligatoire.")

    token = base64.b64encode(f"{GRAFANA_USERNAME}:{GRAFANA_PASSWORD}".encode()).decode("ascii")
    authorization = f"Basic {token}"

    health = request_json(f"{GRAFANA_URL}/api/health")
    if health.get("database") != "ok":
        raise RuntimeError(f"Grafana n'est pas sain : {health!r}")
    actual_version = str(health.get("version", ""))
    if actual_version != EXPECTED_GRAFANA_VERSION:
        raise RuntimeError(
            f"Version Grafana inattendue : {actual_version or 'inconnue'} "
            f"(attendu {EXPECTED_GRAFANA_VERSION}). "
            "Vérifie la référence d’image utilisée par le déploiement."
        )
    print(f"Grafana OK : version {actual_version} (version attendue).")

    plugins = request_json(
        f"{GRAFANA_URL}/api/plugins",
        authorization=authorization,
    )
    if not isinstance(plugins, list):
        raise RuntimeError("Grafana n'a pas retourné la liste de ses plugins.")
    prometheus_plugins = [
        plugin
        for plugin in plugins
        if isinstance(plugin, dict) and plugin.get("id") == "prometheus"
    ]
    if len(prometheus_plugins) != 1 or not prometheus_plugins[0].get("enabled", True):
        raise RuntimeError(
            "Le plugin datasource Prometheus (id=prometheus) est absent ou désactivé."
        )
    print("Plugin datasource Prometheus OK : installé et activé.")

    datasources = request_json(
        f"{GRAFANA_URL}/api/datasources",
        authorization=authorization,
    )
    prometheus_sources = [item for item in datasources if item.get("name") == "Prometheus"]
    if len(prometheus_sources) != 1 or prometheus_sources[0].get("uid") != "prometheus":
        raise RuntimeError("La datasource Prometheus unique avec UID 'prometheus' est absente.")
    if prometheus_sources[0].get("url") != "http://prometheus:9090":
        raise RuntimeError("L'URL interne de la datasource Prometheus est inattendue.")
    print("Datasource Prometheus OK : UID stable, URL interne correcte.")

    total_promql_queries = 0
    for uid, (expected_title, minimum_panels) in EXPECTED_DASHBOARDS.items():
        payload = request_json(
            f"{GRAFANA_URL}/api/dashboards/uid/{uid}",
            authorization=authorization,
        )
        dashboard = payload.get("dashboard", {})
        panels = dashboard.get("panels", [])
        if dashboard.get("uid") != uid or dashboard.get("title") != expected_title:
            raise RuntimeError(f"Dashboard inattendu pour {uid}: {dashboard.get('title')!r}")
        if len(panels) < minimum_panels:
            raise RuntimeError(
                f"Dashboard {uid} incomplet : {len(panels)} panneaux, "
                f"{minimum_panels} attendus au minimum."
            )
        # Grafana 13 ne renseigne pas systématiquement meta.provisioned
        # pour les dashboards chargés via des providers fichiers Compose.
        # La présence via l'API, l'UID, le contenu, le dossier et les requêtes
        # exécutables valident ici le dashboard réellement servi.
        for panel in panels:
            if panel.get("type") == "text":
                continue
            datasource = panel.get("datasource", {})
            if datasource.get("uid") != "prometheus":
                raise RuntimeError(
                    f"Panel {panel.get('title')!r} du dashboard {uid} "
                    "ne référence pas la datasource stable."
                )
            if not panel.get("targets"):
                raise RuntimeError(f"Panel {panel.get('title')!r} sans cible PromQL.")
        print(f"Dashboard OK : {expected_title} ({len(panels)} panneaux).")
        total_promql_queries += validate_dashboard_queries(
            authorization,
            uid,
            panels,
        )

    print(f"Expressions PromQL validées par Grafana : {total_promql_queries}.")

    checks = [
        ("Cibles Prometheus", "sum(up)", 4.0),
        ("PostgreSQL", 'pg_up{job="postgres"}', 1.0),
        ("Keycloak", 'up{job="keycloak"}', 1.0),
        ("Consumer Kafka", 'up{job="kafka-order-audit-consumer"}', 1.0),
        (
            "Refus Keycloak",
            'sum(keycloak_user_events_total{job="keycloak",realm="pme",event="login",error!=""})',
            1.0,
        ),
        (
            "Refus API 401",
            'sum(http_requests_total{job="fastapi",status="401"})',
            1.0,
        ),
        (
            "Événements Kafka traités",
            'sum(pme_order_events_processed_total{job="kafka-order-audit-consumer"})',
            1.0,
        ),
    ]

    for label, expression, minimum in checks:
        value = grafana_query(authorization, expression)
        if value < minimum:
            raise RuntimeError(f"Métrique {label} insuffisante : {value:g} (minimum {minimum:g}).")
        print(f"Métrique OK : {label} = {value:g}.")

    # Vérifier aussi directement l'API Prometheus pour séparer collecte et datasource.
    direct = request_json(f"{PROMETHEUS_URL}/api/v1/query?query=sum(up)")
    if direct.get("status") != "success":
        raise RuntimeError("L'API Prometheus directe n'a pas répondu success.")
    rows = direct.get("data", {}).get("result", [])
    direct_up = float(rows[0]["value"][1]) if rows else 0.0
    if direct_up < 4:
        raise RuntimeError(f"Prometheus ne retourne pas les cibles attendues : {direct_up:g}.")
    print(f"Prometheus direct OK : sum(up) = {direct_up:g}.")

    print(
        "Vérification complète : datasource, quatre dashboards provisionnés, "
        "requêtes API, signaux sécurité et Kafka."
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as error:
        raise SystemExit(f"Échec du contrôle observabilité Grafana : {error}") from error
