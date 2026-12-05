#!/usr/bin/env bash
# Injecte puis restaure une panne d'un membre secondaire etcd dans le labo K3d.
# Le script refuse tout contexte autre que le cluster local pme-demo.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname "$0")/.." && pwd)"
CONTEXT="${PME_KUBE_CONTEXT:-k3d-pme-demo}"
SERVER_CONTAINER="${PME_K3D_FAILURE_SERVER:-k3d-pme-demo-server-2}"
TIMEOUT_SECONDS="${PME_K3D_FAILURE_TIMEOUT_SECONDS:-120}"
EXPECTED_AGENTS="${PME_K3D_AGENTS:-3}"
KUBECTL_BIN="${KUBECTL_BIN:-$ROOT_DIR/.local/bin/kubectl}"
STOPPED_BY_SCRIPT="false"

die() {
  echo "ERREUR : $*" >&2
  exit 1
}

if [[ "$CONTEXT" != "k3d-pme-demo" ]]; then
  die "Contexte refusé : ce test ne peut agir que sur k3d-pme-demo."
fi
if [[ "$SERVER_CONTAINER" != "k3d-pme-demo-server-1" && "$SERVER_CONTAINER" != "k3d-pme-demo-server-2" ]]; then
  die "Seul un serveur secondaire (server-1 ou server-2) peut être arrêté par ce test."
fi
[[ -x "$KUBECTL_BIN" ]] || die "kubectl est introuvable : $KUBECTL_BIN"
command -v docker >/dev/null 2>&1 || die "Docker est requis."
command -v python3 >/dev/null 2>&1 || die "Python 3 est requis."
[[ "$TIMEOUT_SECONDS" =~ ^[1-9][0-9]*$ ]] || die "PME_K3D_FAILURE_TIMEOUT_SECONDS doit être un entier positif."
[[ "$EXPECTED_AGENTS" =~ ^[1-9][0-9]*$ ]] || die "PME_K3D_AGENTS doit être un entier positif."

cleanup() {
  local running
  if [[ "$STOPPED_BY_SCRIPT" == "true" ]]; then
    running="$(docker inspect --format '{{.State.Running}}' "$SERVER_CONTAINER" 2>/dev/null || echo false)"
    if [[ "$running" != "true" ]]; then
      echo "Restauration de sécurité : redémarrage de $SERVER_CONTAINER."
      docker start "$SERVER_CONTAINER" >/dev/null || true
    fi
  fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

kube() {
  "$KUBECTL_BIN" --context "$CONTEXT" "$@"
}

check_etcd_ready() {
  local readyz
  readyz="$(kube get --raw='/readyz?verbose' 2>/dev/null)" || return 1
  printf '%s\n' "$readyz" | python3 -c '
import sys
lines = sys.stdin.read().splitlines()
raise SystemExit(0 if any("etcd" in line.lower() and line.strip().lower().endswith("ok") for line in lines) else 1)
'
}

wait_for_etcd() {
  local deadline=$((SECONDS + TIMEOUT_SECONDS))
  while (( SECONDS < deadline )); do
    if check_etcd_ready; then
      return 0
    fi
    sleep 2
  done
  return 1
}

echo "Vérification initiale du cluster, de sa topologie et du quorum etcd."
PATH="$ROOT_DIR/.local/bin:$PATH" python3 "$ROOT_DIR/scripts/check_k3d_lab_topology.py" \
  --context "$CONTEXT" --expected-servers 3 --expected-agents "$EXPECTED_AGENTS" \
  || die "La topologie K3d n'est pas saine avant l'exercice."
kube get node "$SERVER_CONTAINER" >/dev/null || die "Le serveur secondaire ciblé n'existe pas dans Kubernetes."
check_etcd_ready || die "Le quorum etcd n'est pas sain avant le test."
[[ "$(docker inspect --format '{{.State.Running}}' "$SERVER_CONTAINER" 2>/dev/null)" == "true" ]] || die "$SERVER_CONTAINER n'est pas démarré."

echo "Arrêt contrôlé du membre secondaire $SERVER_CONTAINER."
docker stop --time 10 "$SERVER_CONTAINER" >/dev/null
STOPPED_BY_SCRIPT="true"

if ! wait_for_etcd; then
  die "L'API n'a pas conservé un contrôle etcd OK dans les $TIMEOUT_SECONDS secondes."
fi
kube get nodes >/dev/null || die "L'API Kubernetes ne répond plus après l'arrêt d'un serveur."
echo "SUCCÈS : l'API reste disponible et etcd conserve son quorum avec un serveur arrêté."

echo "Redémarrage de $SERVER_CONTAINER."
docker start "$SERVER_CONTAINER" >/dev/null
STOPPED_BY_SCRIPT="false"

kube wait --for=condition=Ready "node/$SERVER_CONTAINER" --timeout="${TIMEOUT_SECONDS}s" >/dev/null || die "$SERVER_CONTAINER n'est pas redevenu Ready."
wait_for_etcd || die "Le quorum etcd n'est pas revenu à l'état OK après redémarrage."
kube get nodes -o wide
echo "SUCCÈS : le serveur est revenu Ready et le quorum etcd est rétabli."
echo "Limite : les nœuds K3d restent hébergés sur un seul hôte Docker/Codespaces."
