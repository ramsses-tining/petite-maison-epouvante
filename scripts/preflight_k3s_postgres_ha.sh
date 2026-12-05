#!/usr/bin/env bash
# Préflight K3s HA et CSI validé pour PostgreSQL/CloudNativePG ; aucun objet n'a été modifié.
set -Eeuo pipefail

: "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le nom exact du contexte K3s HA approuvé.}"

kube() {
  command kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

command -v kubectl >/dev/null 2>&1 || { echo "kubectl est requis." >&2; exit 1; }
kube cluster-info >/dev/null

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/preflight_k3s_storage.sh
echo "Préflight K3s HA et CSI validé pour PostgreSQL/CloudNativePG ; aucun objet n'a été modifié."
