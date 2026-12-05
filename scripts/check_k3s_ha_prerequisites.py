#!/usr/bin/env python3
"""Read-only preflight for the PME K3s HA control plane, workers and storage."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from typing import Any

CONTROL_PLANE_ROLE = "control-plane"
WORKER_ROLE = "worker"
ROLE_LABEL = "pme.io/role"
ZONE_LABEL = "topology.kubernetes.io/zone"
STORAGE_CLASS = "pme-ha-block"
MINIMUM_NODES_PER_POOL = 3


class PreflightError(ValueError):
    """Raised when the live cluster does not meet the documented HA baseline."""


def _is_ready(node: dict[str, Any]) -> bool:
    return any(
        condition.get("type") == "Ready" and condition.get("status") == "True"
        for condition in node.get("status", {}).get("conditions", [])
    )


def _node_name(node: dict[str, Any]) -> str:
    return str(node.get("metadata", {}).get("name", "<unnamed>"))


def validate_prerequisites(
    server_version: str,
    nodes: list[dict[str, Any]],
    storage: dict[str, Any],
    readyz_output: str,
) -> dict[str, Any]:
    """Validate cluster topology and StorageClass without changing any resource."""
    errors: list[str] = []
    if not server_version.startswith("v1.36."):
        errors.append(
            f"Kubernetes 1.36.x est requis pour la matrice K3s/CNPG/Strimzi, reçu : {server_version!r}"
        )

    etcd_ready = any(
        "etcd" in line.lower() and "ok" in line.lower()
        for line in readyz_output.splitlines()
    )
    if not etcd_ready:
        errors.append("Le contrôle etcd de l'API /readyz?verbose n'est pas OK.")

    control_plane = [
        node
        for node in nodes
        if node.get("metadata", {}).get("labels", {}).get(ROLE_LABEL) == CONTROL_PLANE_ROLE
        and _is_ready(node)
    ]
    workers = [
        node
        for node in nodes
        if node.get("metadata", {}).get("labels", {}).get(ROLE_LABEL) == WORKER_ROLE
        and _is_ready(node)
        and not node.get("spec", {}).get("unschedulable", False)
    ]

    if len(control_plane) < MINIMUM_NODES_PER_POOL:
        errors.append(
            f"Au moins 3 serveurs control-plane Ready sont requis, détectés : {len(control_plane)}."
        )
    if len(workers) < MINIMUM_NODES_PER_POOL:
        errors.append(
            f"Au moins 3 workers Ready et planifiables sont requis, détectés : {len(workers)}."
        )

    def zones_for(pool: list[dict[str, Any]], label: str) -> set[str]:
        zones: set[str] = set()
        missing: list[str] = []
        for node in pool:
            zone = node.get("metadata", {}).get("labels", {}).get(ZONE_LABEL)
            if isinstance(zone, str) and zone.strip():
                zones.add(zone)
            else:
                missing.append(_node_name(node))
        if missing:
            errors.append(f"Label de zone absent sur {label} : {', '.join(missing)}.")
        return zones

    control_plane_zones = zones_for(control_plane, "control-plane")
    worker_zones = zones_for(workers, "workers")

    if len(control_plane_zones) < MINIMUM_NODES_PER_POOL:
        errors.append(
            "Les trois serveurs control-plane doivent couvrir trois zones distinctes "
            f"(zones observées : {sorted(control_plane_zones)})."
        )
    if len(worker_zones) < MINIMUM_NODES_PER_POOL:
        errors.append(
            "Les trois workers doivent couvrir trois zones distinctes "
            f"(zones observées : {sorted(worker_zones)})."
        )
    uncovered = control_plane_zones - worker_zones
    if uncovered:
        errors.append(
            "Les workers ne couvrent pas les zones du control-plane : "
            + ", ".join(sorted(uncovered))
            + "."
        )

    provisioner = storage.get("provisioner", "")
    binding = storage.get("volumeBindingMode", "Immediate")
    reclaim_policy = storage.get("reclaimPolicy", "Delete")
    expansion = storage.get("allowVolumeExpansion", False)
    if not isinstance(provisioner, str) or not provisioner or provisioner == "rancher.io/local-path":
        errors.append(
            f"La StorageClass {STORAGE_CLASS} doit utiliser un provisionneur CSI externe, reçu : {provisioner!r}."
        )
    if binding != "WaitForFirstConsumer":
        errors.append(
            f"La StorageClass {STORAGE_CLASS} doit utiliser WaitForFirstConsumer, reçu : {binding!r}."
        )
    if reclaim_policy != "Retain":
        errors.append(
            f"La StorageClass {STORAGE_CLASS} doit utiliser reclaimPolicy=Retain, reçu : {reclaim_policy!r}."
        )
    if expansion is not True:
        errors.append(f"La StorageClass {STORAGE_CLASS} doit autoriser l'extension des PVC.")

    if errors:
        raise PreflightError("\n".join(f"- {error}" for error in errors))

    return {
        "control_plane": sorted(_node_name(node) for node in control_plane),
        "control_plane_zones": sorted(control_plane_zones),
        "workers": sorted(_node_name(node) for node in workers),
        "worker_zones": sorted(worker_zones),
        "provisioner": provisioner,
        "volume_binding_mode": binding,
        "reclaim_policy": reclaim_policy,
        "expansion": expansion,
    }


def kubectl_output(context: str, *command: str) -> str:
    """Run kubectl with an explicit context; never use the current context."""
    completed = subprocess.run(
        ["kubectl", "--context", context, *command],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout


def run_preflight(context: str) -> tuple[str, dict[str, Any]]:
    version_data = json.loads(kubectl_output(context, "version", "-o", "json"))
    server_version = version_data.get("serverVersion", {}).get("gitVersion", "")
    nodes_data = json.loads(kubectl_output(context, "get", "nodes", "-o", "json"))
    storage = json.loads(
        kubectl_output(context, "get", "storageclass", STORAGE_CLASS, "-o", "json")
    )
    readyz_output = kubectl_output(context, "get", "--raw=/readyz?verbose")
    result = validate_prerequisites(
        server_version,
        nodes_data.get("items", []),
        storage,
        readyz_output,
    )
    return server_version, result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Nom exact du contexte Kubernetes approuvé.")
    args = parser.parse_args()
    context = args.context.strip()
    if not context:
        parser.error("--context ne peut pas être vide.")

    try:
        version, result = run_preflight(context)
    except subprocess.CalledProcessError as exc:
        command = " ".join(str(part) for part in (exc.cmd or []))
        print(
            f"Préflight K3s HA impossible ; échec de la commande kubectl liée au contexte {context!r}: {command}",
            file=sys.stderr,
        )
        return 2
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Préflight K3s HA impossible : réponse API ou exécution kubectl invalide ({exc}).", file=sys.stderr)
        return 2
    except PreflightError as exc:
        print(f"Préflight K3s HA refusé pour le contexte {context!r} :\n{exc}", file=sys.stderr)
        return 1

    print(f"Contexte Kubernetes : {context}")
    print(f"Version API : {version}")
    print(
        f"Control-plane/etcd : {len(result['control_plane'])} Ready dans "
        f"{len(result['control_plane_zones'])} zones ({', '.join(result['control_plane'])})"
    )
    print(
        f"Workers : {len(result['workers'])} Ready/planifiables dans "
        f"{len(result['worker_zones'])} zones ({', '.join(result['workers'])})"
    )
    print(
        f"StorageClass {STORAGE_CLASS} : {result['provisioner']}, "
        f"{result['volume_binding_mode']}, reclaimPolicy={result['reclaim_policy']}, "
        f"expansion={str(result['expansion']).lower()}"
    )
    print("API /readyz : contrôle etcd OK.")
    print("Préflight K3s HA réussi ; aucune ressource n'a été créée ou modifiée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
