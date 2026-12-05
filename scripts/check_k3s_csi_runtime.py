#!/usr/bin/env python3
"""Read-only checks for CSI registration and real PostgreSQL/Kafka PVCs on K3s."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from typing import Any

STORAGE_CLASS = "pme-ha-block"
WORKER_ROLE = "worker"
ROLE_LABEL = "pme.io/role"
STANDARD_ZONE_KEY = "topology.kubernetes.io/zone"
DEFAULT_TOPOLOGY_KEY = STANDARD_ZONE_KEY
DATA_NAMESPACE = "pme-data"
MESSAGING_NAMESPACE = "pme-messaging"
MIN_DATA_CLAIMS = 3
MIN_KAFKA_CLAIMS = 6


class StorageCheckError(ValueError):
    """Raised when the installed CSI driver or provisioned volumes are incomplete."""


def _ready(node: dict[str, Any]) -> bool:
    return any(
        item.get("type") == "Ready" and item.get("status") == "True"
        for item in node.get("status", {}).get("conditions", [])
    )


def _name(resource: dict[str, Any]) -> str:
    return str(resource.get("metadata", {}).get("name", "<unnamed>"))


def validate_driver_topology(
    storage: dict[str, Any],
    workers: list[dict[str, Any]],
    csi_driver: dict[str, Any],
    csinodes: list[dict[str, Any]],
    topology_key: str = DEFAULT_TOPOLOGY_KEY,
) -> dict[str, Any]:
    """Validate StorageClass, CSIDriver and per-worker CSI node registration."""
    errors: list[str] = []
    provisioner = storage.get("provisioner")
    if not isinstance(provisioner, str) or not provisioner or provisioner == "rancher.io/local-path":
        errors.append(
            f"{STORAGE_CLASS} doit utiliser un provisionneur CSI externe, reçu : {provisioner!r}."
        )
    if storage.get("volumeBindingMode") != "WaitForFirstConsumer":
        errors.append(f"{STORAGE_CLASS} doit utiliser WaitForFirstConsumer.")
    if storage.get("reclaimPolicy") != "Retain":
        errors.append(f"{STORAGE_CLASS} doit utiliser reclaimPolicy=Retain.")
    if storage.get("allowVolumeExpansion") is not True:
        errors.append(f"{STORAGE_CLASS} doit autoriser l'extension des PVC.")

    driver_name = csi_driver.get("metadata", {}).get("name")
    if not provisioner or driver_name != provisioner:
        errors.append(
            f"Le CSIDriver enregistré ({driver_name!r}) doit correspondre au provisionneur "
            f"de {STORAGE_CLASS} ({provisioner!r})."
        )

    ready_workers = [
        node
        for node in workers
        if node.get("metadata", {}).get("labels", {}).get(ROLE_LABEL) == WORKER_ROLE
        and _ready(node)
        and not node.get("spec", {}).get("unschedulable", False)
    ]
    if len(ready_workers) < 3:
        errors.append(
            f"Au moins trois workers Ready et planifiables sont requis pour le CSI, "
            f"détectés : {len(ready_workers)}."
        )

    standard_to_driver: dict[str, set[str]] = {}
    driver_to_standard: dict[str, set[str]] = {}
    for node in ready_workers:
        node_name = _name(node)
        labels = node.get("metadata", {}).get("labels", {})
        standard_zone = labels.get(STANDARD_ZONE_KEY)
        driver_zone = labels.get(topology_key)
        if not isinstance(standard_zone, str) or not standard_zone.strip():
            errors.append(f"{node_name}: label {STANDARD_ZONE_KEY} absent.")
        if not isinstance(driver_zone, str) or not driver_zone.strip():
            errors.append(f"{node_name}: label de topologie CSI {topology_key} absent.")
        if isinstance(standard_zone, str) and standard_zone.strip() and isinstance(driver_zone, str) and driver_zone.strip():
            standard_to_driver.setdefault(standard_zone, set()).add(driver_zone)
            driver_to_standard.setdefault(driver_zone, set()).add(standard_zone)

    standard_zones = set(standard_to_driver)
    driver_zones = set(driver_to_standard)
    if len(standard_zones) < 3:
        errors.append(
            f"Les workers doivent couvrir trois zones Kubernetes distinctes, reçu : {sorted(standard_zones)}."
        )
    if len(driver_zones) < 3:
        errors.append(
            f"Le CSI doit exposer trois domaines topologiques distincts via {topology_key}, "
            f"reçu : {sorted(driver_zones)}."
        )
    for standard_zone, mapped in standard_to_driver.items():
        if len(mapped) != 1:
            errors.append(
                f"La zone Kubernetes {standard_zone!r} correspond à plusieurs valeurs CSI : {sorted(mapped)}."
            )
    for driver_zone, mapped in driver_to_standard.items():
        if len(mapped) != 1:
            errors.append(
                f"La valeur topologique CSI {driver_zone!r} couvre plusieurs zones Kubernetes : {sorted(mapped)}."
            )

    csinode_by_name = {_name(item): item for item in csinodes}
    registered_nodes: list[str] = []
    for node in ready_workers:
        node_name = _name(node)
        csinode = csinode_by_name.get(node_name)
        if csinode is None:
            errors.append(f"{node_name}: objet CSINode absent.")
            continue
        driver_entries = csinode.get("spec", {}).get("drivers", [])
        entry = next((item for item in driver_entries if item.get("name") == provisioner), None)
        if entry is None:
            errors.append(f"{node_name}: pilote CSI {provisioner!r} non enregistré.")
            continue
        node_id = entry.get("nodeID")
        if not isinstance(node_id, str) or not node_id.strip():
            errors.append(f"{node_name}: nodeID CSI absent ou vide.")
        topology_keys = entry.get("topologyKeys", [])
        if topology_key not in topology_keys:
            errors.append(
                f"{node_name}: le CSI ne publie pas la clé topologique {topology_key!r} dans CSINode."
            )
        registered_nodes.append(node_name)

    if errors:
        raise StorageCheckError("\n".join(f"- {item}" for item in errors))

    return {
        "provisioner": provisioner,
        "workers": sorted(_name(item) for item in ready_workers),
        "registered_nodes": sorted(registered_nodes),
        "kubernetes_zones": sorted(standard_zones),
        "csi_zones": sorted(driver_zones),
        "topology_key": topology_key,
    }


def _items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    result = payload.get("items", [])
    if not isinstance(result, list) or not all(isinstance(item, dict) for item in result):
        raise StorageCheckError("Réponse Kubernetes items[] absente ou invalide.")
    return result


def _pv_topology_values(pv: dict[str, Any], topology_key: str) -> set[str]:
    affinity = pv.get("spec", {}).get("nodeAffinity", {}).get("required", {})
    values: set[str] = set()
    for term in affinity.get("nodeSelectorTerms", []):
        for expression in term.get("matchExpressions", []):
            if expression.get("key") == topology_key and expression.get("operator") == "In":
                values.update(
                    value for value in expression.get("values", [])
                    if isinstance(value, str) and value
                )
    return values


def validate_workload_volumes(
    data_pvcs: dict[str, Any],
    messaging_pvcs: dict[str, Any],
    pvs_payload: dict[str, Any],
    provisioner: str,
    topology_key: str = DEFAULT_TOPOLOGY_KEY,
    known_topology_values: set[str] | None = None,
) -> dict[str, Any]:
    """Validate the bound CSI volumes backing the three CNPG and six Kafka claims."""
    errors: list[str] = []
    pv_by_name = {_name(item): item for item in _items(pvs_payload)}
    namespaces = (
        (DATA_NAMESPACE, _items(data_pvcs), MIN_DATA_CLAIMS),
        (MESSAGING_NAMESPACE, _items(messaging_pvcs), MIN_KAFKA_CLAIMS),
    )
    counts: dict[str, int] = {}
    checked_pvs: list[str] = []
    affinity_pvs: list[str] = []

    for namespace, claims, minimum in namespaces:
        counts[namespace] = len(claims)
        if len(claims) < minimum:
            errors.append(
                f"{namespace}: au moins {minimum} PVC sont attendus, détectés : {len(claims)}."
            )
        for claim in claims:
            claim_name = _name(claim)
            spec = claim.get("spec", {})
            if spec.get("storageClassName") != STORAGE_CLASS:
                errors.append(
                    f"{namespace}/{claim_name}: StorageClass attendue {STORAGE_CLASS!r}, "
                    f"reçu : {spec.get('storageClassName')!r}."
                )
            if claim.get("status", {}).get("phase") != "Bound":
                errors.append(
                    f"{namespace}/{claim_name}: PVC non Bound "
                    f"(phase={claim.get('status', {}).get('phase')!r})."
                )
                continue

            volume_name = spec.get("volumeName")
            if not isinstance(volume_name, str) or not volume_name:
                errors.append(f"{namespace}/{claim_name}: volumeName absent malgré le statut Bound.")
                continue
            pv = pv_by_name.get(volume_name)
            if pv is None:
                errors.append(f"{namespace}/{claim_name}: PV {volume_name!r} absent de l'API.")
                continue

            pv_spec = pv.get("spec", {})
            csi = pv_spec.get("csi", {})
            if csi.get("driver") != provisioner:
                errors.append(
                    f"PV {volume_name}: pilote CSI {csi.get('driver')!r}, attendu {provisioner!r}."
                )
            if pv_spec.get("storageClassName") != STORAGE_CLASS:
                errors.append(f"PV {volume_name}: StorageClass différente de {STORAGE_CLASS}.")
            if pv_spec.get("persistentVolumeReclaimPolicy") != "Retain":
                errors.append(f"PV {volume_name}: persistentVolumeReclaimPolicy doit être Retain.")
            claim_ref = pv_spec.get("claimRef", {})
            if claim_ref.get("namespace") != namespace or claim_ref.get("name") != claim_name:
                errors.append(
                    f"PV {volume_name}: claimRef ne correspond pas à {namespace}/{claim_name}."
                )

            topology_values = _pv_topology_values(pv, topology_key)
            if topology_values:
                affinity_pvs.append(volume_name)
                if known_topology_values and not topology_values.issubset(known_topology_values):
                    errors.append(
                        f"PV {volume_name}: affinité topologique hors des valeurs CSI connues : "
                        f"{sorted(topology_values - known_topology_values)}."
                    )
            checked_pvs.append(volume_name)

    if errors:
        raise StorageCheckError("\n".join(f"- {item}" for item in errors))

    return {
        "pvc_counts": counts,
        "bound_csi_pvs": sorted(checked_pvs),
        "pvs_with_topology_affinity": sorted(affinity_pvs),
    }


def kubectl_output(context: str, *command: str) -> str:
    """Run kubectl with an explicit context; never use the active default context."""
    completed = subprocess.run(
        ["kubectl", "--context", context, *command],
        check=True,
        capture_output=True,
        text=True,
    )
    return completed.stdout


def _json_output(context: str, *command: str) -> dict[str, Any]:
    payload = json.loads(kubectl_output(context, *command))
    if not isinstance(payload, dict):
        raise StorageCheckError(f"Réponse JSON inattendue pour kubectl {' '.join(command)}.")
    return payload


def run_check(context: str, phase: str, topology_key: str) -> dict[str, Any]:
    """Read live CSI state; optional workload phase checks already-created PVCs."""
    storage = _json_output(context, "get", "storageclass", STORAGE_CLASS, "-o", "json")
    workers = _json_output(context, "get", "nodes", "-l", f"{ROLE_LABEL}={WORKER_ROLE}", "-o", "json")
    provisioner = storage.get("provisioner")
    if not isinstance(provisioner, str) or not provisioner:
        raise StorageCheckError(f"Provisionneur absent de la StorageClass {STORAGE_CLASS}.")
    csi_driver = _json_output(context, "get", "csidriver", provisioner, "-o", "json")
    csinodes = _json_output(context, "get", "csinode", "-o", "json")
    result = validate_driver_topology(
        storage,
        _items(workers),
        csi_driver,
        _items(csinodes),
        topology_key,
    )
    if phase == "workloads":
        data_pvcs = _json_output(context, "get", "pvc", "-n", DATA_NAMESPACE, "-o", "json")
        messaging_pvcs = _json_output(context, "get", "pvc", "-n", MESSAGING_NAMESPACE, "-o", "json")
        pvs = _json_output(context, "get", "pv", "-o", "json")
        result["volumes"] = validate_workload_volumes(
            data_pvcs,
            messaging_pvcs,
            pvs,
            provisioner,
            topology_key,
            set(result["csi_zones"]),
        )
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--context", required=True, help="Nom exact du contexte Kubernetes approuvé.")
    parser.add_argument(
        "--phase",
        choices=("driver", "workloads"),
        default="driver",
        help="driver vérifie le CSI ; workloads vérifie aussi les PVC PostgreSQL et Kafka liés.",
    )
    parser.add_argument(
        "--topology-key",
        default=os.environ.get("PME_CSI_TOPOLOGY_KEY", DEFAULT_TOPOLOGY_KEY),
        help="Clé de zone exposée par le CSI sur les nœuds.",
    )
    args = parser.parse_args()
    context = args.context.strip()
    topology_key = args.topology_key.strip()
    if not context:
        parser.error("--context ne peut pas être vide.")
    if not topology_key:
        parser.error("--topology-key ne peut pas être vide.")

    try:
        result = run_check(context, args.phase, topology_key)
    except subprocess.CalledProcessError as exc:
        command = " ".join(str(part) for part in (exc.cmd or []))
        print(
            f"Contrôle CSI impossible pour le contexte {context!r} ; commande kubectl en échec : {command}",
            file=sys.stderr,
        )
        return 2
    except (json.JSONDecodeError, OSError) as exc:
        print(f"Contrôle CSI impossible : réponse API ou exécution kubectl invalide ({exc}).", file=sys.stderr)
        return 2
    except StorageCheckError as exc:
        print(f"Contrôle CSI refusé pour le contexte {context!r} :\n{exc}", file=sys.stderr)
        return 1

    print(f"Contexte Kubernetes : {context}")
    print(f"StorageClass : {STORAGE_CLASS} / provisionneur CSI : {result['provisioner']}")
    print(
        f"CSI enregistré sur {len(result['registered_nodes'])} workers : "
        f"{', '.join(result['registered_nodes'])}"
    )
    print(
        f"Topologie contrôlée : {len(result['kubernetes_zones'])} zones Kubernetes, "
        f"{len(result['csi_zones'])} valeurs CSI via {result['topology_key']}"
    )
    if args.phase == "workloads":
        volumes = result["volumes"]
        print(
            f"PVC liés : {volumes['pvc_counts'][DATA_NAMESPACE]} PostgreSQL, "
            f"{volumes['pvc_counts'][MESSAGING_NAMESPACE]} Kafka ; "
            f"{len(volumes['bound_csi_pvs'])} PV CSI avec reclaimPolicy=Retain"
        )
        print(f"PV exposant une affinité de zone : {len(volumes['pvs_with_topology_affinity'])}")
    print("Contrôle CSI réussi ; aucune ressource Kubernetes n'a été créée ou modifiée.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
