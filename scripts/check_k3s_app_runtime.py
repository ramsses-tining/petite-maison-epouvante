#!/usr/bin/env python3
"""Vérifie les manifests Kubernetes des workers Kafka applicatifs PME."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "deploy/k3s/app-runtime"
EXPECTED_IMAGE = (
    "ghcr.io/ramsses-tining/petite-maison-epouvante-api:"
    "sha-c26f973fe96d584f9ec87682a6a2c77d053ed122"
    "@sha256:dacef1c8cd368cc3d606394c16f9795e135de395c46e18fc0435f538799a1371"
)
HEALTH_PORT = 9108
METRICS_PORT = 9109
EXPECTED_PROBES = {
    "startupProbe": {
        "path": "/health/live",
        "periodSeconds": 2,
        "timeoutSeconds": 2,
        "failureThreshold": 60,
    },
    "readinessProbe": {
        "path": "/health/ready",
        "periodSeconds": 5,
        "timeoutSeconds": 2,
        "failureThreshold": 2,
    },
    "livenessProbe": {
        "path": "/health/live",
        "periodSeconds": 20,
        "timeoutSeconds": 2,
        "failureThreshold": 3,
    },
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def load_yaml(path: Path) -> list[dict]:
    documents = list(yaml.safe_load_all(path.read_text(encoding="utf-8")))
    return [document for document in documents if document]


def validate_health_probes(container: dict, expected_name: str) -> None:
    """Contrôler le port de santé et les délais des probes Kubernetes."""
    ports = {
        item.get("name"): item.get("containerPort")
        for item in container.get("ports", [])
    }
    expected_ports = {"health": HEALTH_PORT}
    if expected_name == "order-audit-consumer":
        expected_ports["metrics"] = METRICS_PORT
    require(
        ports == expected_ports,
        f"{expected_name}: ports attendus {expected_ports}, reçus {ports}.",
    )

    for probe_name, expected in EXPECTED_PROBES.items():
        probe = container.get(probe_name, {})
        http_get = probe.get("httpGet", {})
        require(
            http_get.get("path") == expected["path"]
            and http_get.get("port") == "health"
            and http_get.get("scheme", "HTTP") == "HTTP",
            f"{expected_name}: cible HTTP incorrecte pour {probe_name}.",
        )
        for field in ("periodSeconds", "timeoutSeconds", "failureThreshold"):
            require(
                probe.get(field) == expected[field],
                f"{expected_name}: {probe_name}.{field} doit valoir {expected[field]}.",
            )


def validate_deployment(deployment: dict, expected_name: str, expected_user: str, expected_secret: str) -> None:
    require(deployment.get("kind") == "Deployment", f"{expected_name}: Deployment requis.")
    metadata = deployment.get("metadata", {})
    require(metadata.get("name") == expected_name, f"Nom Deployment incorrect : {expected_name}.")
    spec = deployment.get("spec", {})
    require(spec.get("replicas") == 2, f"{expected_name}: deux replicas requis.")
    selector = spec.get("selector", {}).get("matchLabels", {})
    pod_template = spec.get("template", {})
    pod_metadata = pod_template.get("metadata", {})
    pod_labels = pod_metadata.get("labels", {})
    require(selector.get("app.kubernetes.io/name") == expected_name, f"{expected_name}: selector incorrect.")
    require(pod_labels.get("app.kubernetes.io/name") == expected_name, f"{expected_name}: label Pod incorrect.")
    require(
        pod_labels.get("app.kubernetes.io/part-of") == "petite-maison-epouvante",
        f"{expected_name}: label de composant absent.",
    )

    pod_spec = pod_template.get("spec", {})
    require(pod_spec.get("automountServiceAccountToken") is False, f"{expected_name}: token ServiceAccount désactivé requis.")
    require(pod_spec.get("terminationGracePeriodSeconds", 0) >= 30, f"{expected_name}: délai d'arrêt propre insuffisant.")
    security = pod_spec.get("securityContext", {})
    require(security.get("runAsNonRoot") is True, f"{expected_name}: runAsNonRoot requis.")
    require(security.get("seccompProfile", {}).get("type") == "RuntimeDefault", f"{expected_name}: seccomp RuntimeDefault requis.")

    spread = pod_spec.get("topologySpreadConstraints", [])
    zone_rules = [
        rule for rule in spread
        if rule.get("topologyKey") == "topology.kubernetes.io/zone"
        and rule.get("minDomains") == 2
        and rule.get("whenUnsatisfiable") == "DoNotSchedule"
    ]
    require(zone_rules, f"{expected_name}: répartition stricte sur deux zones requise.")

    containers = pod_spec.get("containers", [])
    require(len(containers) == 1, f"{expected_name}: un conteneur applicatif attendu.")
    container = containers[0]
    require(container.get("image") == EXPECTED_IMAGE, f"{expected_name}: image API non épinglée sur le digest CI attendu.")
    validate_health_probes(container, expected_name)
    container_security = container.get("securityContext", {})
    require(container_security.get("allowPrivilegeEscalation") is False, f"{expected_name}: privilege escalation interdite.")
    require(container_security.get("readOnlyRootFilesystem") is True, f"{expected_name}: root filesystem en lecture seule requis.")
    require(
        "ALL" in container_security.get("capabilities", {}).get("drop", []),
        f"{expected_name}: toutes les capabilities doivent être supprimées.",
    )
    require(container.get("resources", {}).get("requests"), f"{expected_name}: requests CPU/mémoire requis.")
    require(container.get("resources", {}).get("limits"), f"{expected_name}: limits CPU/mémoire requis.")

    env_from = container.get("envFrom", [])
    require(
        any(item.get("configMapRef", {}).get("name") == "pme-kafka-client-config" for item in env_from),
        f"{expected_name}: ConfigMap Kafka non sensible absente.",
    )
    env = {item.get("name"): item for item in container.get("env", [])}
    require(env.get("KAFKA_SASL_USERNAME", {}).get("value") == expected_user, f"{expected_name}: username SCRAM inattendu.")
    require("KAFKA_SASL_PASSWORD" not in env, f"{expected_name}: aucun mot de passe Kafka en variable.")
    for variable, key in (("POSTGRES_USER", "username"), ("POSTGRES_PASSWORD", "password")):
        source = env.get(variable, {}).get("valueFrom", {}).get("secretKeyRef", {})
        require(
            source.get("name") == "pme-postgres-app" and source.get("key") == key,
            f"{expected_name}: {variable} doit venir du Secret PostgreSQL.",
        )
    require(
        env.get("POSTGRES_HOST", {}).get("value") == "pme-postgres-ha-rw.pme-data.svc.cluster.local",
        f"{expected_name}: le service RW CNPG doit être utilisé.",
    )

    volumes = {volume.get("name"): volume for volume in pod_spec.get("volumes", [])}
    mounts = {mount.get("name"): mount for mount in container.get("volumeMounts", [])}
    require(mounts.get("kafka-cluster-ca", {}).get("readOnly") is True, f"{expected_name}: CA Kafka non montée en lecture seule.")
    require(mounts.get("kafka-auth", {}).get("readOnly") is True, f"{expected_name}: Secret SCRAM non monté en lecture seule.")
    require(mounts.get("tmp", {}).get("mountPath") == "/tmp", f"{expected_name}: volume temporaire explicite requis.")
    require(
        volumes.get("kafka-cluster-ca", {}).get("secret", {}).get("secretName") == "pme-kafka-cluster-ca",
        f"{expected_name}: Secret CA incorrect.",
    )
    require(
        volumes.get("kafka-auth", {}).get("secret", {}).get("secretName") == expected_secret,
        f"{expected_name}: Secret SCRAM dédié incorrect.",
    )
    require("tmp" in volumes and "emptyDir" in volumes["tmp"], f"{expected_name}: /tmp doit être un emptyDir.")


def main() -> int:
    try:
        kustomization = yaml.safe_load((BASE / "kustomization.yaml").read_text(encoding="utf-8"))
        require(kustomization.get("kind") == "Kustomization", "Kustomization requis.")
        require(kustomization.get("namespace") == "pme-app", "Namespace applicatif incorrect.")
        require(
            set(kustomization.get("resources", []))
            == {"namespace.yaml", "workloads.yaml", "disruption-budgets.yaml", "network-policy.yaml"},
            "La couche app-runtime doit déclarer précisément ses quatre ressources.",
        )

        namespace = yaml.safe_load((BASE / "namespace.yaml").read_text(encoding="utf-8"))
        require(namespace.get("kind") == "Namespace", "namespace.yaml doit déclarer Namespace.")
        require(namespace.get("metadata", {}).get("name") == "pme-app", "Namespace pme-app requis.")
        labels = namespace.get("metadata", {}).get("labels", {})
        require(labels.get("pod-security.kubernetes.io/enforce") == "restricted", "Pod Security restricted requis.")

        workload_docs = load_yaml(BASE / "workloads.yaml")
        require(not any(doc.get("kind") == "Secret" for doc in workload_docs), "Aucun Secret ne doit être versionné.")
        deployments = {
            doc.get("metadata", {}).get("name"): doc
            for doc in workload_docs
            if doc.get("kind") == "Deployment"
        }
        require(set(deployments) == {"outbox-relay", "order-audit-consumer"}, "Les deux Deployments workers sont requis.")
        validate_deployment(
            deployments["outbox-relay"],
            "outbox-relay",
            "pme-outbox-relay",
            "pme-kafka-outbox-relay",
        )
        validate_deployment(
            deployments["order-audit-consumer"],
            "order-audit-consumer",
            "pme-order-audit-consumer",
            "pme-kafka-order-audit-consumer",
        )

        services = [doc for doc in workload_docs if doc.get("kind") == "Service"]
        require(
            any(
                service.get("metadata", {}).get("name") == "order-audit-consumer"
                and any(
                    port.get("port") == METRICS_PORT
                    and port.get("targetPort") == "metrics"
                    for port in service.get("spec", {}).get("ports", [])
                )
                for service in services
            ),
            "Service de métriques du consommateur absent ou mal raccordé.",
        )

        budgets = load_yaml(BASE / "disruption-budgets.yaml")
        require(
            {doc.get("metadata", {}).get("name") for doc in budgets}
            == {"outbox-relay", "order-audit-consumer"},
            "Un PDB est requis pour chaque worker.",
        )
        for budget in budgets:
            require(budget.get("spec", {}).get("minAvailable") == 1, "Chaque PDB doit préserver au moins un Pod.")

        policies = load_yaml(BASE / "network-policy.yaml")
        require(len(policies) == 1 and policies[0].get("kind") == "NetworkPolicy", "NetworkPolicy applicative requise.")
        policy = policies[0]
        require(policy.get("spec", {}).get("policyTypes") == ["Egress"], "La politique doit limiter l'egress uniquement.")
        selector = policy.get("spec", {}).get("podSelector", {})
        expressions = selector.get("matchExpressions", [])
        require(
            selector.get("matchLabels", {}) == {}
            and len(expressions) == 1
            and expressions[0].get("key") == "app.kubernetes.io/name"
            and expressions[0].get("operator") == "In"
            and set(expressions[0].get("values", []))
            == {"outbox-relay", "order-audit-consumer"},
            "La NetworkPolicy doit sélectionner uniquement les deux workers Kafka.",
        )
        rendered_policy = (BASE / "network-policy.yaml").read_text(encoding="utf-8")
        for expected in ("pme-messaging", "pme-data", "kube-system", "9093", "5432", "kube-dns"):
            require(expected in rendered_policy, f"Autorisation réseau attendue absente : {expected}.")

        postgres_sync = (ROOT / "scripts/sync_k3s_postgres_client_secret.sh").read_text(encoding="utf-8")
        require("umask 077" in postgres_sync and "set +x" in postgres_sync, "Le script PostgreSQL doit protéger ses secrets.")
        require("--from-file=username=" in postgres_sync and "--from-file=password=" in postgres_sync, "Les Secrets doivent être transmis via fichiers.")
        require("--from-literal" not in postgres_sync, "Aucun secret ne doit être transmis en argument littéral.")
        apply_script = (ROOT / "scripts/apply_k3s_app_runtime.sh").read_text(encoding="utf-8")
        require("PME_KUBE_CONTEXT" in apply_script and "check_k3s_app_runtime.py" in apply_script, "Le script d'application doit imposer le contexte et le préflight.")

        print("K3s app-runtime validé : digest API, probes HTTP 9108, métriques 9109, deux zones, PDB, réseau worker-only et Secrets hors Git.")
        print("Les manifests ne déploient ni API/Keycloak de production ni cluster externe.")
        return 0
    except (OSError, AttributeError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"Échec du contrôle K3s app-runtime : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
