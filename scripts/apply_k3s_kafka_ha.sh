#!/usr/bin/env bash
# Applique les CR Kafka HA après préflight ; l'application crée de vrais PVC.
set -Eeuo pipefail

: "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le nom exact du contexte K3s HA approuvé.}"

kube() {
  command kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

bash scripts/preflight_k3s_kafka_ha.sh
kube wait --namespace pme-messaging --for=condition=Available \
  deployment/strimzi-cluster-operator --timeout=300s
kube wait --for=condition=Established --timeout=180s \
  crd/kafkas.kafka.strimzi.io \
  crd/kafkanodepools.kafka.strimzi.io \
  crd/kafkatopics.kafka.strimzi.io \
  crd/kafkausers.kafka.strimzi.io

kube apply -k deploy/k3s/kafka-ha

ready_timeout="${KAFKA_READY_TIMEOUT:-900s}"
if ! kube wait --namespace pme-messaging --for=condition=Ready \
  kafka/pme-kafka --timeout="$ready_timeout"; then
  echo "Le cluster Kafka n'est pas Ready dans le délai prévu. Diagnostic :" >&2
  kube get kafka,kafkanodepool,kafkatopic,kafkauser -n pme-messaging -o wide >&2 || true
  kube get pods,pvc -n pme-messaging -o wide >&2 || true
  kube describe kafka pme-kafka -n pme-messaging >&2 || true
  exit 1
fi

echo "Kafka Strimzi est Ready. Vérifier pools, topics, ACL et métriques selon docs/31-kafka-ha-strimzi.md."
