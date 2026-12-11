#!/usr/bin/env python3
"""Read-only runtime validation for the single multi-node Codespaces K3d lab."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any

ROLE_LABEL = "pme.io/role"
ZONE_LABEL = "topology.kubernetes.io/zone"
CONTROL_PLANE_ROLE = "control-plane"
WORKER_ROLE = "worker"
STATELESS_DEPLOYMENTS = (
    "api",
    "frontend",
    "outbox-relay",
    "order-audit-consumer",
)


class LabTopologyError(ValueError):
    """Raised when the local K3d topology or workload placement is incomplete."""


def _ready(node: dict[str, Any]) -> bool:
    return any(
        item.get("type") == "Ready" and item.get("status") == "True"
        for item in node.get("status", {}).get("conditions", [])
    )


def _name(node: dict[str, Any]) -> str:
    return str(node.get("metadata", {}).get("name", "<unnamed>"))


def validate_topology(
    server_version: str,
    nodes: list[dict[str, Any]],
    readyz_output: str,
    expected_servers: int = 3,
    expected_agents: int = 3,
    require_etcd: bool | None = None,
) -> dict[str, Any]:
    """Validate the control plane, workers, datastore readiness and lab zones."""
    errors: list[str] = []
    if require_etcd is None:
        require_etcd = expected_servers > 1
    if not server_version.startswith("v1.36."):
        errors.append(
            f"Kubernetes 1.36.x est attendu pour ce laboratoire, reçu : {server_version!r}."
        )

    control_plane = [
        node
        for node in nodes
        if node.get("metadata", {}).get("labels", {}).get(ROLE_LABEL) == CONTROL_PLANE_ROLE
        and _ready(node)
    ]
    workers = [
        node
        for node in nodes
        if node.get("metadata", {}).get("labels", {}).get(ROLE_LABEL) == WORKER_ROLE
        and _ready(node)
        and not node.get("spec", {}).get("unschedulable", False)
    ]

    if len(control_plane) != expected_servers:
        errors.append(
            f"{expected_servers} serveurs control-plane Ready attendus, "
            f"{len(control_plane)} détectés."
        )
    if len(workers) != expected_agents:
        errors.append(
            f"{expected_agents} workers Ready et planifiables attendus, {len(workers)} détectés."
        )

    if require_etcd:
        for node in control_plane:
            labels = node.get("metadata", {}).get("labels", {})
            if "node-role.kubernetes.io/etcd" not in labels:
                errors.append(f"{_name(node)} n'est pas identifié comme membre etcd.")

    def collect_zones(pool: list[dict[str, Any]], label: str) -> set[str]:
        zones: set[str] = set()
        for node in pool:
            zone = node.get("metadata", {}).get("labels", {}).get(ZONE_LABEL)
            if isinstance(zone, str) and zone.strip():
                zones.add(zone)
            else:
                errors.append(f"Label de zone absent sur {_name(node)} ({label}).")
        return zones

    control_plane_zones = collect_zones(control_plane, "control-plane")
    worker_zones = collect_zones(workers, "workers")

    if len(control_plane_zones) != expected_servers:
        errors.append(
            f"Les serveurs doivent porter {expected_servers} label(s) de zone distinct(s) ; "
            f"zones observées : {sorted(control_plane_zones)}."
        )
    required_worker_zones = min(expected_agents, 3)
    if len(worker_zones) < required_worker_zones:
        errors.append(
            f"Au moins {required_worker_zones} zone(s) worker distincte(s) attendue(s), "
            f"zones observées : {sorted(worker_zones)}."
        )
    if expected_agents >= 3 and worker_zones != control_plane_zones:
        errors.append(
            "Les workers doivent couvrir les trois labels de zone du control-plane "
            "dans le laboratoire complet."
        )

    etcd_ready = any(
        "etcd" in line.lower() and line.strip().lower().endswith("ok")
        for line in readyz_output.splitlines()
    )
    if require_etcd and not etcd_ready:
        errors.append("Le contrôle etcd de l'API /readyz?verbose n'est pas OK.")

    if errors:
        raise LabTopologyError("\n".join(f"- {error}" for error in errors))

    return {
        "control_plane": sorted(_name(node) for node in control_plane),
        "control_plane_zones": sorted(control_plane_zones),
        "workers": sorted(_name(node) for node in workers),
        "worker_zones": sorted(worker_zones),
        "etcd_ready": etcd_ready,
    }


def validate_workload_placement(
    nodes: list[dict[str, Any]],
    pods: list[dict[str, Any]],
    expected_agents: int,
    expected_replicas: int = 2,
) -> dict[str, int]:
    """Ensure Pods use the selected schedulable pool and replica counts are met."""
    if expected_replicas < 1:
        raise ValueError("expected_replicas doit être positif.")
    node_roles = {
        _name(node): node.get("metadata", {}).get("labels", {}).get(ROLE_LABEL) for node in nodes
    }
    errors: list[str] = []
    allowed_node_roles = {WORKER_ROLE}
    if expected_agents == 0:
        allowed_node_roles.add(CONTROL_PLANE_ROLE)

    for pod in pods:
        pod_name = pod.get("metadata", {}).get("name", "<unnamed>")
        node_name = pod.get("spec", {}).get("nodeName")
        phase = pod.get("status", {}).get("phase")
        if not node_name:
            errors.append(f"Pod {pod_name} n'est pas encore planifié.")
            continue
        if node_roles.get(node_name) not in allowed_node_roles:
            expected_role = "control-plane" if expected_agents == 0 else "worker"
            errors.append(
                f"Pod {pod_name} est planifié sur {node_name}, rôle attendu : {expected_role}."
            )
        if phase not in {"Running", "Succeeded"}:
            errors.append(f"Pod {pod_name} n'est pas opérationnel (phase={phase!r}).")

    spread: dict[str, int] = {}
    minimum_hosts = (
        1 if expected_agents == 0 else min(2, expected_agents, expected_replicas)
    )
    for deployment in STATELESS_DEPLOYMENTS:
        matching = [
            pod
            for pod in pods
            if pod.get("metadata", {}).get("labels", {}).get("app.kubernetes.io/name") == deployment
            and any(
                condition.get("type") == "Ready" and condition.get("status") == "True"
                for condition in pod.get("status", {}).get("conditions", [])
            )
        ]
        hosts = {
            pod.get("spec", {}).get("nodeName")
            for pod in matching
            if pod.get("spec", {}).get("nodeName")
        }
        spread[deployment] = len(hosts)
        if len(matching) < expected_replicas:
            errors.append(
                f"Le déploiement {deployment} doit avoir {expected_replicas} Pod(s) Ready ; "
                f"{len(matching)} détecté(s)."
            )
        if len(hosts) < minimum_hosts:
            errors.append(
                f"Le déploiement {deployment} doit couvrir au moins "
                f"{minimum_hosts} worker(s), hôtes observés : {sorted(hosts)}."
            )

    if errors:
        raise LabTopologyError("\n".join(f"- {error}" for error in errors))
    return spread


def kubectl_output(context: str, *command: str) -> str:
    """Run kubectl with an explicit context."""
    completed = subprocess.run(
        ["kubectl", "--context", context, *command],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout


def run_check(
    context: str,
    expected_servers: int,
    expected_agents: int,
    expected_replicas: int,
    require_etcd: bool | None,
    namespace: str | None,
) -> tuple[dict[str, Any], dict[str, int] | None]:
    version = json.loads(kubectl_output(context, "version", "-o", "json"))
    server_version = version.get("serverVersion", {}).get("gitVersion", "")
    nodes_data = json.loads(kubectl_output(context, "get", "nodes", "-o", "json"))
    nodes = nodes_data.get("items", [])
    readyz = kubectl_output(context, "get", "--raw=/readyz?verbose")
    topology = validate_topology(
        server_version, nodes, readyz, expected_servers, expected_agents, require_etcd
    )
    placement = None
    if namespace:
        pods_data = json.loads(
            kubectl_output(context, "get", "pods", "-n", namespace, "-o", "json")
        )
        placement = validate_workload_placement(
            nodes, pods_data.get("items", []), expected_agents, expected_replicas
        )
    return topology, placement


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Contexte Kubernetes exact.")
    parser.add_argument("--expected-servers", type=int, default=3)
    parser.add_argument("--expected-agents", type=int, default=3)
    parser.add_argument("--expected-replicas", type=int, default=2)
    parser.add_argument(
        "--datastore",
        choices=("sqlite", "etcd"),
        help="Type de datastore attendu ; par défaut, etcd est exigé à partir de deux serveurs.",
    )
    parser.add_argument(
        "--namespace",
        help="Vérifier aussi le placement et les réplicas de ce namespace applicatif.",
    )
    args = parser.parse_args()
    context = args.context.strip()
    if not context:
        parser.error("--context ne peut pas être vide.")
    if args.expected_servers < 1 or args.expected_agents < 0 or args.expected_replicas < 1:
        parser.error(
            "Le nombre de serveurs et de réplicas doit être positif ; "
            "le nombre d'agents peut être nul."
        )
    require_etcd = None if args.datastore is None else args.datastore == "etcd"

    try:
        topology, placement = run_check(
            context,
            args.expected_servers,
            args.expected_agents,
            args.expected_replicas,
            require_etcd,
            args.namespace,
        )
    except subprocess.CalledProcessError as exc:
        command = " ".join(str(part) for part in (exc.cmd or []))
        print(
            f"Contrôle K3d impossible pour le contexte {context!r} : {command}",
            file=sys.stderr,
        )
        return 2
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Réponse Kubernetes invalide : {exc}.", file=sys.stderr)
        return 2
    except LabTopologyError as exc:
        print(f"Topologie K3d refusée pour {context!r} :\n{exc}", file=sys.stderr)
        return 1

    print(f"Contexte : {context}")
    print(f"Control-plane/etcd Ready : {len(topology['control_plane'])}")
    for name in topology["control_plane"]:
        print(f"  - {name}")
    print(
        f"Workers Ready/planifiables : {len(topology['workers'])} "
        f"({', '.join(topology['workers'])})"
    )
    print(
        "Zones de laboratoire : "
        f"control-plane={', '.join(topology['control_plane_zones'])}; "
        f"workers={', '.join(topology['worker_zones'])}"
    )
    if topology["etcd_ready"]:
        print("API /readyz : contrôle etcd OK.")
    else:
        print("Datastore local SQLite : aucun quorum etcd revendiqué.")
    if placement is not None:
        print("Placement applicatif sur le pool de nœuds autorisé : validé.")
        for name, hosts in sorted(placement.items()):
            print(f"  - {name} : réparti sur {hosts} worker(s)")
    print(
        "Limite : les nœuds K3d partagent un seul hôte Docker ; "
        "les zones sont des labels de laboratoire."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
