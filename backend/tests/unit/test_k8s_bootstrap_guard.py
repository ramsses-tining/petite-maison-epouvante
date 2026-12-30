"""Tests de sécurité du bootstrap Kubernetes : aucun contexte distant autorisé."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
BOOTSTRAP_SCRIPT = REPOSITORY_ROOT / "scripts" / "bootstrap-k8s-demo.sh"

FAKE_KUBECTL = """#!/usr/bin/env bash
set -Eeuo pipefail
printf '%s\\n' "$*" >> "$KUBECTL_CALL_LOG"
if [[ "${1:-}" == "config" && "${2:-}" == "current-context" ]]; then
  printf '%s\\n' "$FAKE_KUBE_CONTEXT"
fi
"""


def run_bootstrap(
    tmp_path: Path,
    context: str,
    selected_context: str | None = None,
    existing_secrets: str | None = None,
    local_https: bool = False,
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    """Exécuter le script dans un dépôt temporaire avec un kubectl simulé."""
    root = tmp_path / "repository"
    scripts_dir = root / "scripts"
    scripts_dir.mkdir(parents=True)
    shutil.copy2(BOOTSTRAP_SCRIPT, scripts_dir / "bootstrap-k8s-demo.sh")

    (root / "infra/keycloak").mkdir(parents=True)
    (root / "infra/keycloak/realm-pme.json").write_text("{}", encoding="utf-8")
    dashboards = root / "infra/observability/grafana/dashboards"
    dashboards.mkdir(parents=True)
    (dashboards / "demo.json").write_text("{}", encoding="utf-8")

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    kubectl = fake_bin / "kubectl"
    kubectl.write_text(FAKE_KUBECTL, encoding="utf-8")
    kubectl.chmod(0o755)

    if existing_secrets is not None:
        local_dir = root / ".local"
        local_dir.mkdir()
        secret_file = local_dir / "k8s-demo-secrets.env"
        secret_file.write_text(existing_secrets, encoding="utf-8")
        secret_file.chmod(0o600)

    call_log = tmp_path / "kubectl-calls.log"
    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}"
    env["KUBECTL_CALL_LOG"] = str(call_log)
    env["FAKE_KUBE_CONTEXT"] = context
    if selected_context is not None:
        env["KUBE_CONTEXT"] = selected_context
    env.pop("CODESPACE_NAME", None)
    env.pop("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", None)
    env["PME_LOCAL_HTTPS"] = "true" if local_https else "false"

    result = subprocess.run(
        ["bash", str(scripts_dir / "bootstrap-k8s-demo.sh")],
        cwd=root,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )
    return result, root, call_log


def test_bootstrap_refuses_remote_context_before_mutating_cluster(
    tmp_path: Path,
) -> None:
    result, root, call_log = run_bootstrap(tmp_path, "production-eks")

    assert result.returncode != 0
    assert "Contexte Kubernetes refusé : production-eks" in result.stderr
    assert call_log.read_text(encoding="utf-8").splitlines() == ["config current-context"]
    assert not (root / ".local").exists()


@pytest.mark.parametrize("context", ["kind-demo", "k3d-demo", "minikube"])
def test_bootstrap_accepts_only_the_documented_local_contexts(
    tmp_path: Path,
    context: str,
) -> None:
    result, root, call_log = run_bootstrap(tmp_path, context)

    assert result.returncode == 0, result.stderr
    assert f"contexte local : {context}" in result.stdout
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert calls[0] == "config current-context"
    assert any(call.startswith("apply -f -") for call in calls)
    assert any(call.startswith("create secret generic pme-demo-secrets") for call in calls)

    secret_file = root / ".local/k8s-demo-secrets.env"
    assert stat.S_IMODE(secret_file.stat().st_mode) == 0o600
    secrets = dict(
        line.split("=", maxsplit=1) for line in secret_file.read_text(encoding="utf-8").splitlines()
    )
    assert set(secrets) == {
        "POSTGRES_PASSWORD",
        "KEYCLOAK_ADMIN_PASSWORD",
        "GRAFANA_ADMIN_PASSWORD",
        "POSTGRES_EXPORTER_PASSWORD",
        "PME_CUSTOMER_PASSWORD",
        "PME_ADMIN_PASSWORD",
    }
    assert all(secrets.values())


def test_bootstrap_can_target_explicit_local_context_without_switching_current_context(
    tmp_path: Path,
) -> None:
    result, root, call_log = run_bootstrap(
        tmp_path, "production-eks", selected_context="k3d-pme-demo"
    )

    assert result.returncode == 0, result.stderr
    assert "contexte local : k3d-pme-demo" in result.stdout
    calls = call_log.read_text(encoding="utf-8").splitlines()
    assert all("production-eks" not in call for call in calls)
    assert all("config current-context" not in call for call in calls)
    assert all(call.startswith("--context k3d-pme-demo ") for call in calls)
    assert sum(call.startswith("--context k3d-pme-demo apply -f -") for call in calls) == 5
    assert any(
        call.startswith("--context k3d-pme-demo create secret generic pme-demo-secrets")
        for call in calls
    )


def test_k8s_orchestrator_refuses_remote_context_before_touching_docker(
    tmp_path: Path,
) -> None:
    orchestrator = REPOSITORY_ROOT / "scripts" / "k8s-demo.sh"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker = fake_bin / "docker"
    docker_calls = tmp_path / "docker-calls.log"
    docker.write_text(
        f'#!/usr/bin/env bash\nprintf \'%s\\n\' "$*" >> "{docker_calls}"\n',
        encoding="utf-8",
    )
    docker.chmod(0o755)

    env = os.environ.copy()
    env["PATH"] = f"{fake_bin}{os.pathsep}{env.get('PATH', '')}"
    env["PME_KUBE_CONTEXT"] = "production-eks"

    result = subprocess.run(
        ["bash", str(orchestrator), "up"],
        cwd=REPOSITORY_ROOT,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=15,
    )

    assert result.returncode != 0
    assert "Contexte Kubernetes refusé : production-eks" in result.stderr
    assert not docker_calls.exists()


def test_bootstrap_adds_exporter_password_without_rotating_existing_secrets(
    tmp_path: Path,
) -> None:
    existing = (
        "POSTGRES_PASSWORD=existing-postgres\n"
        "KEYCLOAK_ADMIN_PASSWORD=existing-keycloak\n"
        "GRAFANA_ADMIN_PASSWORD=existing-grafana\n"
    )
    result, root, _call_log = run_bootstrap(tmp_path, "k3d-pme-demo", existing_secrets=existing)

    assert result.returncode == 0, result.stderr
    secret_file = root / ".local/k8s-demo-secrets.env"
    assert stat.S_IMODE(secret_file.stat().st_mode) == 0o600
    secrets = dict(
        line.split("=", maxsplit=1) for line in secret_file.read_text(encoding="utf-8").splitlines()
    )
    assert secrets["POSTGRES_PASSWORD"] == "existing-postgres"
    assert secrets["KEYCLOAK_ADMIN_PASSWORD"] == "existing-keycloak"
    assert secrets["GRAFANA_ADMIN_PASSWORD"] == "existing-grafana"
    assert secrets["POSTGRES_EXPORTER_PASSWORD"]
    assert secrets["PME_CUSTOMER_PASSWORD"]
    assert secrets["PME_ADMIN_PASSWORD"]
    assert len(secret_file.read_text(encoding="utf-8").splitlines()) == 6


def test_k8s_demo_user_provisioner_creates_customer_and_admin_accounts() -> None:
    provisioner = (REPOSITORY_ROOT / "deploy/k8s/base/provision-demo-users.py").read_text(
        encoding="utf-8"
    )

    assert "PME_CUSTOMER_USERNAME" in provisioner
    assert "PME_ADMIN_USERNAME" in provisioner
    assert '"customer"' in provisioner
    assert '"admin"' in provisioner
    assert "reset-password" in provisioner


def test_k8s_prometheus_jobs_match_grafana_dashboard_queries() -> None:
    prometheus_config = (REPOSITORY_ROOT / "deploy/k8s/base/configmap.yaml").read_text(
        encoding="utf-8"
    )
    application = (REPOSITORY_ROOT / "deploy/k8s/base/application.yaml").read_text(encoding="utf-8")
    k8s_script = (REPOSITORY_ROOT / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    postgres_exporter = (REPOSITORY_ROOT / "deploy/k8s/base/postgres-exporter.yaml").read_text(
        encoding="utf-8"
    )
    dashboard = json.loads(
        (REPOSITORY_ROOT / "infra/observability/grafana/dashboards/pme-overview.json").read_text(
            encoding="utf-8"
        )
    )

    expected_jobs = {
        "fastapi",
        "postgres",
        "keycloak",
        "kafka-order-audit-consumer",
    }
    for job in expected_jobs:
        assert f"job_name: {job}" in prometheus_config

    # Les compteurs FastAPI sont locaux à chaque processus : chaque replica doit
    # être découvert séparément afin que les agrégations 401/403 ne soient pas aléatoires.
    assert "name: api-headless" in application
    assert "clusterIP: None" in application
    assert "api-headless.pme-demo.svc.cluster.local" in prometheus_config
    assert "Vérification de la découverte de chaque Pod API" in k8s_script
    assert "Prometheus scrappe" in k8s_script

    query_text = " ".join(
        target.get("expr", "")
        for panel in dashboard["panels"]
        for target in panel.get("targets", [])
    )
    for job in expected_jobs:
        assert f'job="{job}"' in query_text

    assert "postgres-exporter:v0.21.1@sha256:" in postgres_exporter
    assert "--datasource.pass-file=/run/secrets/postgres-exporter/password" in postgres_exporter
    assert "DATA_SOURCE_PASS" not in postgres_exporter
    assert "POSTGRES_EXPORTER_PASSWORD" in postgres_exporter
    assert "alerts.yml" in prometheus_config


def test_k8s_grafana_datasource_uid_matches_dashboard_panels() -> None:
    prometheus_config = (REPOSITORY_ROOT / "deploy/k8s/base/configmap.yaml").read_text(
        encoding="utf-8"
    )
    datasource_start = prometheus_config.index("  datasource.yaml: |")
    dashboards_start = prometheus_config.index("  dashboards.yaml: |", datasource_start)
    datasource_config = prometheus_config[datasource_start:dashboards_start]

    dashboard = json.loads(
        (REPOSITORY_ROOT / "infra/observability/grafana/dashboards/pme-overview.json").read_text(
            encoding="utf-8"
        )
    )
    panel_uids = {
        panel.get("datasource", {}).get("uid")
        for panel in dashboard["panels"]
        if panel.get("datasource", {}).get("uid")
    }

    assert "deleteDatasources:" in datasource_config
    assert "- name: Prometheus" in datasource_config
    assert "uid: prometheus" in datasource_config
    assert panel_uids == {"prometheus"}


def test_bootstrap_does_not_rotate_existing_demo_user_secrets(
    tmp_path: Path,
) -> None:
    existing = (
        "POSTGRES_PASSWORD=stable-postgres\n"
        "KEYCLOAK_ADMIN_PASSWORD=stable-keycloak\n"
        "GRAFANA_ADMIN_PASSWORD=stable-grafana\n"
        "POSTGRES_EXPORTER_PASSWORD=stable-exporter\n"
        "PME_CUSTOMER_PASSWORD=stable-customer\n"
        "PME_ADMIN_PASSWORD=stable-admin\n"
    )
    result, root, _call_log = run_bootstrap(tmp_path, "k3d-pme-demo", existing_secrets=existing)

    assert result.returncode == 0, result.stderr
    secret_file = root / ".local/k8s-demo-secrets.env"
    assert stat.S_IMODE(secret_file.stat().st_mode) == 0o600
    assert secret_file.read_text(encoding="utf-8") == existing


def test_k8s_runtime_services_keep_readonly_rootfs_with_scoped_writable_paths() -> None:
    keycloak = (REPOSITORY_ROOT / "deploy/k8s/base/keycloak.yaml").read_text(encoding="utf-8")
    kafka = (REPOSITORY_ROOT / "deploy/k8s/base/kafka.yaml").read_text(encoding="utf-8")
    application = (REPOSITORY_ROOT / "deploy/k8s/base/application.yaml").read_text(encoding="utf-8")
    vite_config = (REPOSITORY_ROOT / "frontend/vite.config.js").read_text(encoding="utf-8")
    frontend_dockerfile = (REPOSITORY_ROOT / "frontend/Dockerfile.k8s").read_text(encoding="utf-8")
    frontend_server = (REPOSITORY_ROOT / "frontend/server.mjs").read_text(encoding="utf-8")

    assert "name: prepare-quarkus-cache" in keycloak
    assert "cp -R /opt/keycloak/lib/quarkus/." in keycloak
    assert "mountPath: /opt/keycloak/lib/quarkus" in keycloak
    assert "mountPath: /opt/keycloak/data\n" in keycloak
    assert "mountPath: /opt/keycloak/data/h2" not in keycloak
    assert "readOnlyRootFilesystem: true" in keycloak

    assert "name: prepare-kafka-config" in kafka
    assert "cp -R /opt/kafka/config/." in kafka
    assert "mountPath: /opt/kafka/config" in kafka
    assert "mountPath: /mnt/shared/config" in kafka
    assert kafka.count("tcpSocket:") == 3
    assert "kafka-broker-api-versions.sh" not in kafka
    assert "readOnlyRootFilesystem: true" in kafka

    # K3d must serve a production build; Vite's cache remains only for Compose.
    assert '--configLoader", "native' not in application
    assert "node_modules/vite/bin/vite.js" not in application
    assert 'cacheDir: "/tmp/vite"' in vite_config
    assert "RUN npm run build" in frontend_dockerfile
    assert 'CMD ["node", "server.mjs"]' in frontend_dockerfile
    assert 'if (pathname === "/healthz")' in frontend_server
    assert 'if (pathname === "/runtime-config.js")' in frontend_server
    assert "readOnlyRootFilesystem: true" in application
    assert "path: /healthz" in application


def test_codespaces_k3d_uses_one_private_edge_origin_and_explicit_oidc_login() -> None:
    """Le navigateur K3d passe par Traefik et lance OIDC en redirection de premier niveau."""
    root = REPOSITORY_ROOT
    devcontainer = json.loads(
        (root / ".devcontainer/devcontainer.json").read_text(encoding="utf-8")
    )
    k8s_script = (root / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    bootstrap = BOOTSTRAP_SCRIPT.read_text(encoding="utf-8")
    application = (root / "deploy/k8s/base/application.yaml").read_text(encoding="utf-8")
    compose = (root / "compose.yaml").read_text(encoding="utf-8")
    auth_provider = (root / "frontend/src/auth/AuthProvider.jsx").read_text(encoding="utf-8")
    frontend_app = (root / "frontend/src/App.jsx").read_text(encoding="utf-8")

    assert 18765 in devcontainer["forwardPorts"]
    assert 8443 not in devcontainer["forwardPorts"]
    assert devcontainer["portsAttributes"]["18765"]["visibility"] == "private"
    assert devcontainer["portsAttributes"]["18765"]["protocol"] == "http"
    assert devcontainer["portsAttributes"]["5173"]["label"] == "Vite direct - Compose uniquement"
    assert 'EDGE_LOCAL_PORT="${PME_EDGE_PORT:-18765}"' in k8s_script
    assert 'start_port_forward edge traefik "$EDGE_LOCAL_PORT" 80 kube-system' in k8s_script
    assert "start_port_forward frontend frontend 5173 5173" not in k8s_script
    assert (
        'PME_EDGE_PORT="$EDGE_LOCAL_PORT" PME_LOCAL_HTTPS="$LOCAL_HTTPS_ENABLED" '
        'PME_K8S_PROFILE="$K8S_PROFILE" KUBE_CONTEXT="$TARGET_CONTEXT"'
    ) in k8s_script
    assert 'EDGE_LOCAL_PORT="${PME_EDGE_PORT:-18765}"' in bootstrap
    assert "VITE_FRONTEND_PUBLIC_URL" in application
    edge_ingress = (root / "deploy/k8s/overlays/edge/ingress.yaml").read_text(encoding="utf-8")
    edge_middlewares = (root / "deploy/k8s/overlays/edge/middlewares.yaml").read_text(
        encoding="utf-8"
    )
    assert "customFrameOptionsValue: SAMEORIGIN" in edge_middlewares
    assert "frame-ancestors 'self'" in edge_middlewares
    assert "contentSecurityPolicy:" in edge_middlewares
    assert "default-src 'none'" in edge_middlewares
    assert "frameDeny: true" in edge_middlewares
    assert "key: FRONTEND_PUBLIC_URL" in application
    assert "VITE_FRONTEND_PUBLIC_URL: ${FRONTEND_PUBLIC_URL:-http://localhost:5173}" in compose

    # Les ports restent privés : pas de check-sso caché qui passe par une iframe.
    assert "checkLoginIframe: false" in auth_provider
    assert 'pkceMethod: "S256"' in auth_provider
    assert "silentCheckSsoRedirectUri" not in auth_provider
    assert "silentCheckSsoFallback" not in auth_provider
    assert 'onLoad: "check-sso"' not in auth_provider
    assert "await keycloak.login({ redirectUri: frontendRedirectUri() })" in auth_provider
    assert "await keycloak.logout({ redirectUri: frontendRedirectUri() })" in auth_provider
    assert "KEYCLOAK_INIT_TIMEOUT_MS" in auth_provider
    assert "function hasAuthorizationResponse()" in auth_provider
    assert "if (hasAuthorizationResponse())" in auth_provider
    assert (
        "La boutique publique ne doit pas interroger Keycloak avant le clic utilisateur."
        in auth_provider
    )
    assert auth_provider.count("await initializeKeycloak()") >= 2
    assert "!auth.ready ? (" in frontend_app
    assert "frontendRedirectUri()" in auth_provider

    # /admin n'est pas couvert par l'Ingress public Keycloak.
    assert "path: /admin" not in edge_ingress
    assert "admin_console_code=" in k8s_script
    assert "--write-out '%{http_code}'" in k8s_script
    assert '[[ "$admin_console_code" == "404" ]]' in k8s_script
    assert (
        'curl --fail --silent --show-error "http://127.0.0.1:'
        '${EDGE_LOCAL_PORT}/admin/realms/master"' not in k8s_script
    )


def test_k3d_cluster_shape_waits_for_node_registration_before_rejecting_topology() -> None:
    """Le bootstrap tolère le délai d'enregistrement des objets Node après k3d create."""
    k8s_script = (REPOSITORY_ROOT / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    verifier = k8s_script.split("verify_local_cluster_shape() {", maxsplit=1)[1].split(
        "\n}\n", maxsplit=1
    )[0]

    assert "for attempt in {1..20}" in verifier
    assert "--request-timeout=5s" in verifier
    assert "sleep 2" in verifier
    assert "return 0" in verifier
    assert 'grep -Fxq "$node" <<< "$node_names"' in verifier
    assert ' | grep -Fxq "$node"' not in verifier
    assert "Aucune ressource ni aucun volume n'a été supprimé" in verifier


def test_k3d_startup_waits_for_api_and_serializes_existing_workloads() -> None:
    """Évite une deuxième vague de démarrages simultanés pendant le bootstrap K3d."""
    k8s_script = (REPOSITORY_ROOT / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    api_waiter = k8s_script.split("wait_for_kubernetes_api() {", maxsplit=1)[1].split(
        "\n}\n", maxsplit=1
    )[0]
    run_up = k8s_script.split("run_up() {", maxsplit=1)[1].split('\ncase "$ACTION" in', maxsplit=1)[
        0
    ]

    assert "for attempt in {1..60}" in api_waiter
    assert "--raw=/readyz --request-timeout=2s" in api_waiter
    assert "sleep 1" in api_waiter
    # Les booléens explicites évitent les tableaux associatifs, absents de Bash 3.2.
    assert 'local existing_api="false" existing_frontend="false"' in run_up
    assert 'local existing_outbox_relay="false" existing_order_audit_consumer="false"' in run_up
    assert 'local existing_prometheus="false" existing_keycloak="false"' in run_up
    assert "local -A " not in run_up
    assert run_up.index("get deployment api") < run_up.index(
        'bash "$ROOT_DIR/scripts/bootstrap-k8s-demo.sh"'
    )
    assert 'case "$deployment" in' in run_up
    assert 'api) existing_workload="$existing_api"' in run_up
    assert 'frontend) existing_workload="$existing_frontend"' in run_up
    assert run_up.index("statefulset/postgres") < run_up.index(
        "rollout restart statefulset/keycloak"
    )
    assert "wait_for_kubernetes_api" in run_up
    assert 'if [[ "$existing_workload" == "true" ]]' in run_up
    assert 'rollout status "deployment/$deployment"' in run_up
    assert (
        "Redémarrage contrôlé de Keycloak, de l'API, du frontend, des workers et de Prometheus"
        not in run_up
    )


def test_k3d_stateful_and_observability_workloads_allow_slow_cold_start() -> None:
    """Ne pas tuer PostgreSQL/Grafana/Prometheus/exporter pendant leur initialisation."""
    root = REPOSITORY_ROOT
    postgres = (root / "deploy/k8s/base/postgres.yaml").read_text(encoding="utf-8")
    monitoring = (root / "deploy/k8s/base/monitoring.yaml").read_text(encoding="utf-8")
    exporter_path = root / "deploy/k8s/base/postgres-exporter.yaml"
    exporter = exporter_path.read_text(encoding="utf-8")

    assert "startupProbe:" in postgres
    assert "pg_isready -U" in postgres
    assert "startupProbe:" in monitoring
    assert "path: /-/ready" in monitoring
    assert "path: /api/health" in monitoring
    assert monitoring.count("failureThreshold: 60") == 2
    assert "startupProbe:" in exporter
    assert "path: /metrics" in exporter
    assert "failureThreshold: 60" in exporter


def test_k3d_orchestrator_retries_only_transient_apiserver_readiness_failures() -> None:
    """Un HTTP 503 du control-plane pendant un rollout ne doit pas abandonner le déploiement."""
    k8s_script = (REPOSITORY_ROOT / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    retry_start = k8s_script.index("kube_with_api_retry() {")
    retry_end = k8s_script.index("wait_http() {", retry_start)
    retry_helper = k8s_script[retry_start:retry_end]
    run_up_start = k8s_script.index("run_up() {")
    run_up_end = k8s_script.index('case "$ACTION" in', run_up_start)
    run_up = k8s_script[run_up_start:run_up_end]

    expected_rollouts = (
        'kube_with_api_retry -n "$NAMESPACE" rollout status statefulset/postgres',
        'kube_with_api_retry -n "$NAMESPACE" rollout status statefulset/keycloak',
        'kube_with_api_retry -n "$NAMESPACE" rollout status statefulset/kafka',
        'kube_with_api_retry -n "$NAMESPACE" rollout status "deployment/$deployment"',
    )
    assert "ServiceUnavailable|apiserver not ready" in retry_helper
    assert "for attempt in {1..5}" in retry_helper
    assert "wait_for_kubernetes_api" in retry_helper
    assert all(command in run_up for command in expected_rollouts)


def test_local_keycloak_cold_start_has_matching_probe_rollout_and_job_windows() -> None:
    """Le démarrage Quarkus à froid doit avoir une fenêtre cohérente sur Mac Intel."""
    root = REPOSITORY_ROOT
    local_resources = (root / "deploy/k8s/overlays/local/local-resources.yaml").read_text(
        encoding="utf-8"
    )
    base_keycloak = (root / "deploy/k8s/base/keycloak.yaml").read_text(encoding="utf-8")
    jobs = (root / "deploy/k8s/base/workers-jobs.yaml").read_text(encoding="utf-8")
    k8s_script = (root / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    local_keycloak = local_resources.split("name: keycloak", maxsplit=1)[1].split(
        "\n---", maxsplit=1
    )[0]
    base_startup_probe = base_keycloak.split("startupProbe:", maxsplit=1)[1].split(
        "readinessProbe:", maxsplit=1
    )[0]

    assert "periodSeconds: 10" in base_startup_probe
    assert "failureThreshold: 30" in base_startup_probe
    assert "failureThreshold: 90" in local_keycloak
    assert "KEYCLOAK_ROLLOUT_TIMEOUT=960" in k8s_script
    assert "KEYCLOAK_JOB_WAIT_TIMEOUT=1200" in k8s_script
    assert (
        'rollout status statefulset/keycloak --timeout="${KEYCLOAK_ROLLOUT_TIMEOUT}s"' in k8s_script
    )
    assert 'job/pme-keycloak-client-config --timeout="${KEYCLOAK_JOB_WAIT_TIMEOUT}s"' in k8s_script
    assert 'job/pme-keycloak-demo-users --timeout="${KEYCLOAK_JOB_WAIT_TIMEOUT}s"' in k8s_script

    for job_name in ("pme-keycloak-client-config", "pme-keycloak-demo-users"):
        job = jobs.split(f"name: {job_name}", maxsplit=1)[1].split("\n---", maxsplit=1)[0]
        assert "activeDeadlineSeconds: 1200" in job


def test_k3d_rerun_does_not_restart_keycloak_when_public_urls_are_unchanged() -> None:
    """Une relance locale conserve le Keycloak déjà initialisé si ses URL n'ont pas changé."""
    k8s_script = (REPOSITORY_ROOT / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    run_up_start = k8s_script.index("run_up() {")
    run_up_end = k8s_script.index('\ncase "$ACTION" in', run_up_start)
    run_up = k8s_script[run_up_start:run_up_end]

    assert 'previous_keycloak_public_url="" previous_keycloak_admin_url=""' in run_up
    assert 'current_keycloak_public_url="" current_keycloak_admin_url=""' in run_up
    assert 'if [[ "$previous_keycloak_public_url" != "$current_keycloak_public_url"' in run_up
    assert '|| "$previous_keycloak_admin_url" != "$current_keycloak_admin_url" ]]; then' in run_up
    assert "URL OIDC inchangées : redémarrage de Keycloak évité" in run_up


def test_k3d_demo_seed_runs_before_public_catalogue_validation() -> None:
    """Une exécution réussie doit peupler le catalogue avant de publier les accès locaux."""
    k8s_script = (REPOSITORY_ROOT / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    run_up_start = k8s_script.index("run_up() {")
    run_up_end = k8s_script.index('\ncase "$ACTION" in', run_up_start)
    run_up = k8s_script[run_up_start:run_up_end]

    seed_at = run_up.index("python -m app.seed_demo")
    edge_forward_at = run_up.index("start_port_forward edge traefik")
    catalogue_check_at = run_up.index("verify_catalogue_and_stock")
    assert seed_at < edge_forward_at < catalogue_check_at


def test_bootstrap_publishes_local_https_urls_and_keeps_admin_private(tmp_path: Path) -> None:
    """Le profil local cert-manager expose une origine HTTPS commune à l'app et à OIDC."""
    result, _root, call_log = run_bootstrap(tmp_path, "k3d-pme-local", local_https=True)
    assert result.returncode == 0, result.stderr
    config_call = next(
        call
        for call in call_log.read_text(encoding="utf-8").splitlines()
        if call.startswith("create configmap pme-public-urls")
    )
    assert "--from-literal=KEYCLOAK_PUBLIC_URL=https://localhost:18443" in config_call
    assert "--from-literal=FRONTEND_PUBLIC_URL=https://localhost:18443" in config_call
    assert "--from-literal=API_PUBLIC_URL=https://localhost:18443" in config_call
    assert "--from-literal=KEYCLOAK_ADMIN_URL=http://localhost:8081" in config_call


def test_local_https_certificate_is_pinned_and_verified() -> None:
    """La CA locale est privée, cert-manager épinglé, et les checks vérifient réellement TLS."""
    root = REPOSITORY_ROOT
    orchestrator = (root / "scripts/k8s-demo.sh").read_text(encoding="utf-8")
    https_script = (root / "scripts/k8s-local-https.sh").read_text(encoding="utf-8")
    trust_script = (root / "scripts/trust-local-ca-macos.sh").read_text(encoding="utf-8")
    overlay_path = root / "deploy/k8s/overlays/local-https/kustomization.yaml"
    overlay = overlay_path.read_text(encoding="utf-8")
    pki = (root / "deploy/k8s/overlays/local-https/local-pki.yaml").read_text(encoding="utf-8")
    ingress_path = root / "deploy/k8s/overlays/local-https/local-ingress.yaml"
    ingress = ingress_path.read_text(encoding="utf-8")
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    assert 'CERT_MANAGER_VERSION="v1.22.0"' in https_script
    assert "CERT_MANAGER_SHA256=" in https_script and "verify_sha256_file" in https_script
    assert "pme-local-root-ca.key" in https_script and "chmod 600" in https_script
    assert ".local/" in gitignore
    assert 'K8S_OVERLAY="local-https"' in orchestrator
    assert "EDGE_TLS_LOCAL_PORT=18443" in orchestrator
    assert 'k8s-local-https.sh" prepare' in orchestrator
    assert 'k8s-local-https.sh" secret' in orchestrator
    assert 'k8s-local-https.sh" wait' in orchestrator
    tls_forward = 'start_port_forward edge-tls traefik "$EDGE_TLS_LOCAL_PORT" 443 kube-system'
    assert tls_forward in orchestrator
    assert "--cacert" in orchestrator
    assert "curl -k" not in orchestrator and "verify=False" not in orchestrator
    assert "sudo security add-trusted-cert" in trust_script
    assert "/Library/Keychains/System.keychain" in trust_script
    assert "local-middlewares.yaml" in overlay
    assert "local-pki.yaml" in overlay
    assert "local-ingress.yaml" in overlay
    assert "secretName: pme-local-tls" in ingress and "websecure" in ingress
    assert 'Strict-Transport-Security: "max-age=0"' in ingress
    assert 'port: "18443"' in ingress
    assert "Issuer" in pki and "Certificate" in pki and "size: 256" in pki
