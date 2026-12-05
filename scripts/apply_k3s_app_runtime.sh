#!/usr/bin/env bash
# Applique uniquement les workers Kafka applicatifs après vérification des dépendances HA.
set -Eeuo pipefail

: "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le contexte du cluster HA approuvé.}"

for command in kubectl python3; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "Commande requise absente : $command" >&2
    exit 1
  }
done

kube() {
  command kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

ROOT_DIR="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"

echo "1/5 — Préflight K3s HA et enregistrement CSI sur les workers"
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/preflight_k3s_storage.sh

echo "2/5 — Contrôle statique local des manifests"
python3 scripts/check_k3s_app_runtime.py

echo "3/5 — Attente des dépendances Strimzi et CloudNativePG"
READY_TIMEOUT="${PME_READY_TIMEOUT:-900s}"
kube wait --namespace pme-messaging --for=condition=Ready kafka/pme-kafka --timeout="$READY_TIMEOUT"
kube wait --namespace pme-messaging --for=condition=Ready kafkauser/pme-outbox-relay --timeout="$READY_TIMEOUT"
kube wait --namespace pme-messaging --for=condition=Ready kafkauser/pme-order-audit-consumer --timeout="$READY_TIMEOUT"
kube wait --namespace pme-data --for=condition=Ready pod -l cnpg.io/cluster=pme-postgres-ha --timeout="$READY_TIMEOUT"

echo "4/5 — Vérification des ConfigMaps et Secrets applicatifs (sans lire leur contenu)"
kube get configmap pme-kafka-client-config --namespace pme-app >/dev/null
for secret in \
  pme-kafka-cluster-ca \
  pme-kafka-outbox-relay \
  pme-kafka-order-audit-consumer \
  pme-postgres-app; do
  kube get secret "$secret" --namespace pme-app >/dev/null
done

echo "5/5 — Application des Deployments et attente des rollouts"
kube apply -k deploy/k3s/app-runtime
kube rollout status deployment/outbox-relay --namespace pme-app --timeout="$READY_TIMEOUT"
kube rollout status deployment/order-audit-consumer --namespace pme-app --timeout="$READY_TIMEOUT"

echo "Workers applicatifs appliqués. La disponibilité Kafka/ACL doit encore être validée par les tests de recette."
