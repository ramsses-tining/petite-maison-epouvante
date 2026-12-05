#!/usr/bin/env bash
# Préflight sans mutation : vérifie K3s 1.36, trois workers/points de zone et CSI HA.
set -Eeuo pipefail

: "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le nom exact du contexte K3s HA approuvé.}"

kube() {
  command kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

command -v kubectl >/dev/null 2>&1 || { echo "kubectl est requis." >&2; exit 1; }
kube cluster-info >/dev/null

python3 - "$PME_KUBE_CONTEXT" <<'PY'
import json
import subprocess
import sys

context = sys.argv[1]

def kubectl_json(*args):
    raw = subprocess.check_output(["kubectl", "--context", context, *args], text=True)
    return json.loads(raw)

version = kubectl_json("version", "-o", "json")
server = version.get("serverVersion", {}).get("gitVersion", "")
if not server.startswith("v1.36."):
    raise SystemExit(
        f"Kubernetes 1.36.x est requis pour cette matrice CNPG/K3s, reçu : {server!r}"
    )

nodes = kubectl_json("get", "nodes", "-o", "json").get("items", [])
zones = set()
workers = []
for node in nodes:
    metadata = node.get("metadata", {})
    labels = metadata.get("labels", {})
    spec = node.get("spec", {})
    conditions = node.get("status", {}).get("conditions", [])
    ready = any(c.get("type") == "Ready" and c.get("status") == "True" for c in conditions)
    control_plane = (
        "node-role.kubernetes.io/control-plane" in labels
        or "node-role.kubernetes.io/master" in labels
    )
    if ready and not spec.get("unschedulable", False) and not control_plane:
        zone = labels.get("topology.kubernetes.io/zone")
        if zone:
            zones.add(zone)
            workers.append(metadata.get("name", "<worker>"))

if len(workers) < 3:
    raise SystemExit(f"Au moins 3 workers Ready et planifiables sont requis, détectés : {len(workers)}")
if len(zones) < 3:
    raise SystemExit(
        "Trois domaines de panne distincts sont requis : "
        f"zones observées={sorted(zones)!r}"
    )

try:
    storage = kubectl_json("get", "storageclass", "pme-ha-block", "-o", "json")
except subprocess.CalledProcessError as exc:
    raise SystemExit(
        "StorageClass pme-ha-block absente. La créer via le CSI du fournisseur avant le déploiement."
    ) from exc

provisioner = storage.get("provisioner", "")
binding = storage.get("volumeBindingMode", "Immediate")
expand = storage.get("allowVolumeExpansion", False)
if not provisioner or provisioner == "rancher.io/local-path":
    raise SystemExit(
        f"pme-ha-block doit être un provisionneur CSI bloc HA, non local-path : {provisioner!r}"
    )
if binding != "WaitForFirstConsumer":
    raise SystemExit(
        "pme-ha-block doit utiliser volumeBindingMode=WaitForFirstConsumer "
        f"pour le placement zonal, reçu : {binding!r}"
    )
if expand is not True:
    raise SystemExit("pme-ha-block doit autoriser l'extension des PVC.")

print(f"Contexte Kubernetes : {context}")
print(f"Cluster API : {server}")
print(f"Workers Ready : {len(workers)} ({', '.join(workers)})")
print(f"Zones indépendantes : {', '.join(sorted(zones))}")
print(f"StorageClass : pme-ha-block ({provisioner}, WaitForFirstConsumer, expansion)")
print("Préflight PostgreSQL HA réussi ; aucune ressource n'a été créée ou modifiée.")
PY
