#!/usr/bin/env bash
# Read-only postflight for the PVCs created by CloudNativePG and Strimzi.
set -Eeuo pipefail

: "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le nom exact du contexte K3s HA approuvé.}"

kube() {
  command kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

for command in kubectl python3; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "Commande requise absente : $command" >&2
    exit 1
  }
done

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

echo "1/2 — Rejouer le préflight K3s et CSI"
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/preflight_k3s_storage.sh

echo "2/2 — Vérifier les PVC/PV PostgreSQL et Kafka déjà provisionnés"
kube cluster-info >/dev/null
topology_key="${PME_CSI_TOPOLOGY_KEY:-topology.kubernetes.io/zone}"
python3 scripts/check_k3s_csi_runtime.py \
  --context "$PME_KUBE_CONTEXT" \
  --phase workloads \
  --topology-key "$topology_key"

echo "Postflight stockage réussi. Aucune ressource Kubernetes n'a été créée ou modifiée."
