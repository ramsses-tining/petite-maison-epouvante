#!/usr/bin/env bash
# Read-only baseline check for the real three-zone K3s HA topology.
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

echo "1/2 — Vérifier l'accès à l'API du contexte explicitement sélectionné"
kube cluster-info >/dev/null

echo "2/2 — Vérifier K3s 1.36, quorum etcd, trois serveurs, trois workers et stockage HA"
python3 scripts/check_k3s_ha_prerequisites.py --context "$PME_KUBE_CONTEXT"
