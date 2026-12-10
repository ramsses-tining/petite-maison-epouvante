"""Contrats statiques des dashboards Prometheus/Grafana PME."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
DASHBOARD_DIR = REPOSITORY_ROOT / "infra/observability/grafana/dashboards"
DASHBOARD_FILES = {
    "pme-overview.json": "pme-overview",
    "pme-security-auth.json": "pme-security-auth",
    "pme-kafka-outbox.json": "pme-kafka-outbox",
    "pme-infrastructure.json": "pme-infrastructure",
}


def load_dashboard(filename: str) -> dict[str, Any]:
    """Charger et parser un dashboard versionné."""
    return json.loads((DASHBOARD_DIR / filename).read_text(encoding="utf-8"))


def get_expressions(dashboard: dict[str, Any]) -> list[str]:
    """Extraire toutes les expressions PromQL des panneaux."""
    return [
        target["expr"]
        for panel in dashboard.get("panels", [])
        for target in panel.get("targets", [])
        if isinstance(target.get("expr"), str)
    ]


def test_all_observability_dashboards_are_valid_and_have_unique_uids() -> None:
    uids: set[str] = set()

    for filename, expected_uid in DASHBOARD_FILES.items():
        dashboard = load_dashboard(filename)
        panels = dashboard.get("panels", [])
        panel_ids = [panel.get("id") for panel in panels]

        assert dashboard.get("uid") == expected_uid
        assert dashboard.get("title")
        assert dashboard.get("description")
        assert len(panels) >= 10
        assert len(panel_ids) == len(set(panel_ids))
        assert expected_uid not in uids
        uids.add(expected_uid)

        for panel in panels:
            assert panel.get("title")
            if panel.get("type") == "text":
                assert panel.get("options", {}).get("content")
                continue

            assert panel.get("description")
            assert panel.get("targets")
            assert panel.get("datasource") == {
                "type": "prometheus",
                "uid": "prometheus",
            }
            for target in panel["targets"]:
                assert target.get("refId")
                assert target.get("expr", "").strip()


def test_dashboard_targets_declare_their_visualization_query_mode() -> None:
    """Les panneaux Stat utilisent l'instantané, les graphiques une plage temporelle."""
    for filename in DASHBOARD_FILES:
        dashboard = load_dashboard(filename)
        for panel in dashboard["panels"]:
            if panel.get("type") == "text":
                continue

            is_stat = panel["type"] == "stat"
            for target in panel["targets"]:
                assert target.get("instant") is is_stat
                assert target.get("range") is (not is_stat)
                assert target.get("format") == ("table" if is_stat else "time_series")
                assert target["expr"].rstrip().endswith("or vector(0)")


def test_security_dashboard_distinguishes_keycloak_and_api_denials() -> None:
    dashboard = load_dashboard("pme-security-auth.json")
    expressions = "\n".join(get_expressions(dashboard))

    assert 'keycloak_user_events_total{job="keycloak",event="login",error!=""}' in expressions
    assert 'keycloak_user_events_total{job="keycloak",event="login",error=""}' in expressions
    assert 'http_requests_total{job="fastapi",status="401"}' in expressions
    assert 'http_requests_total{job="fastapi",status="403"}' in expressions
    assert 'http_requests_total{job="fastapi",status=~"401|403"}' in expressions

    # Les métriques restent agrégées : jamais d'identifiant ou de secret en label.
    forbidden_labels = re.compile(r"\b(username|email|session|sub|access_token)\s*=")
    assert not forbidden_labels.search(expressions)


def test_kafka_dashboard_uses_only_existing_consumer_metrics() -> None:
    dashboard = load_dashboard("pme-kafka-outbox.json")
    expressions = "\n".join(get_expressions(dashboard))

    for metric in (
        "pme_order_events_processed_total",
        "pme_order_events_retried_total",
        "pme_order_events_duplicated_total",
        "pme_order_events_dead_lettered_total",
        "pme_order_events_consumer_lag",
    ):
        assert metric in expressions

    assert "au moins une fois" in dashboard["description"].lower()
    assert "ne pas présenter" in dashboard["description"].lower()
    assert "exactly-once" in dashboard["description"].lower()


def test_overview_dashboard_contains_operational_kpis_and_explanations() -> None:
    dashboard = load_dashboard("pme-overview.json")
    titles = {panel["title"] for panel in dashboard["panels"]}

    assert {
        "Cibles UP",
        "Débit API",
        "Erreurs HTTP 5xx",
        "Latence API p95",
        "PostgreSQL",
        "Keycloak",
        "Refus de connexion · 1 h",
        "Consumer Kafka",
        "Alertes actives",
        "DLQ · événements / 1 h",
    }.issubset(titles)

    explanation = next(panel for panel in dashboard["panels"] if panel.get("type") == "text")
    assert "LOGIN_ERROR" in explanation["options"]["content"]
    assert "Alertmanager" in explanation["options"]["content"]


def test_http_metrics_keep_exact_status_codes_for_security_panels() -> None:
    main_source = (REPOSITORY_ROOT / "backend/app/main.py").read_text(encoding="utf-8")
    metrics_tests = (REPOSITORY_ROOT / "backend/tests/api/test_metrics_endpoint.py").read_text(
        encoding="utf-8"
    )

    assert "should_group_status_codes=False" in main_source
    assert 'status="401"' in metrics_tests
    assert "should_instrument_requests_inprogress=True" in main_source


def test_api_auth_denial_alert_is_aligned_between_compose_and_k3s() -> None:
    compose_alerts = (REPOSITORY_ROOT / "infra/observability/prometheus/alerts.yml").read_text(
        encoding="utf-8"
    )
    k8s_config = (REPOSITORY_ROOT / "deploy/k8s/base/configmap.yaml").read_text(encoding="utf-8")

    assert "PmeApiAuthDenialsHigh" in compose_alerts
    assert "PmeApiAuthDenialsHigh" in k8s_config
    assert 'status=~"401|403"' in compose_alerts
    assert 'status=~"401|403"' in k8s_config


def test_k8s_grafana_dashboard_provider_reloads_configmap_files() -> None:
    configmap = (REPOSITORY_ROOT / "deploy/k8s/base/configmap.yaml").read_text(encoding="utf-8")
    dashboards_section = configmap.split("  dashboards.yaml: |", maxsplit=1)[1]

    assert "updateIntervalSeconds: 30" in dashboards_section
    assert "path: /etc/grafana/dashboards" in dashboards_section


def test_grafana_dashboard_checker_does_not_require_optional_provisioned_metadata() -> None:
    checker = (REPOSITORY_ROOT / "scripts/check_observability_stack.py").read_text(encoding="utf-8")

    assert 'payload.get("meta", {}).get("provisioned")' not in checker
    assert 'dashboard.get("uid") != uid' in checker
    assert "validate_dashboard_queries" in checker


def test_failed_login_probe_uses_an_ephemeral_account_not_business_users() -> None:
    script = (REPOSITORY_ROOT / "scripts/simulate_keycloak_failed_login.py").read_text(
        encoding="utf-8"
    )

    assert "pme-metrics-probe-" in script
    assert "authorize_with_invalid_password" in script
    assert "LOGIN_ERROR" in script
    assert "/auth/me" in script
    assert "client-demo" not in script
    assert "admin-demo" not in script
    assert "KEYCLOAK_ADMIN_PASSWORD" in script


def test_infrastructure_dashboard_keeps_kpis_readable_in_four_columns() -> None:
    """Les cartes KPI ne doivent pas être comprimées sur une seule ligne."""
    dashboard = load_dashboard("pme-infrastructure.json")
    kpis = sorted(
        (panel for panel in dashboard["panels"] if panel["type"] == "stat"),
        key=lambda panel: panel["id"],
    )

    assert len(kpis) == 8
    actual_layout = [
        tuple(panel["gridPos"][key] for key in ("x", "y", "w"))
        for panel in kpis
    ]
    expected_layout = [
        (0, 0, 6),
        (6, 0, 6),
        (12, 0, 6),
        (18, 0, 6),
        (0, 4, 6),
        (6, 4, 6),
        (12, 4, 6),
        (18, 4, 6),
    ]
    assert actual_layout == expected_layout

    charts = [panel for panel in dashboard["panels"] if panel["type"] == "timeseries"]
    assert charts
    assert min(panel["gridPos"]["y"] for panel in charts) >= 8
