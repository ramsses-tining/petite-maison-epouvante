#!/usr/bin/env bash
# Installe Strimzi 1.3.1 à partir des artefacts officiels vérifiés.
# N'installe PAS le cluster Kafka, ne crée aucun stockage et ne provisionne aucune infrastructure.
set -Eeuo pipefail

: "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le nom exact du contexte K3s HA approuvé.}"

kube() {
  command kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

readonly STRIMZI_VERSION="1.3.1"
readonly STRIMZI_NAMESPACE="pme-messaging"
readonly RELEASE_BASE="https://github.com/strimzi/strimzi-kafka-operator/releases/download/${STRIMZI_VERSION}"
readonly CRDS_URL="${RELEASE_BASE}/strimzi-crds-${STRIMZI_VERSION}.yaml"
readonly CRDS_SHA256="09f6db7000e27d6121e02334e666a55f06f8d62a9124e66adee6c84ec010bf41"
readonly OPERATOR_URL="${RELEASE_BASE}/strimzi-cluster-operator-${STRIMZI_VERSION}.yaml"
readonly OPERATOR_SHA256="557c1452cbf58f80714858b25203cb644de5b15edb1e9adf6bf7fcf8b22a1931"

for command in kubectl curl sha256sum sed grep python3; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "Commande requise absente : $command" >&2
    exit 1
  }
done

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
PME_KUBE_CONTEXT="$PME_KUBE_CONTEXT" bash scripts/preflight_k3s_storage.sh

kube cluster-info >/dev/null
server_version="$(kube version -o json | python3 -c 'import json,sys; print(json.load(sys.stdin)["serverVersion"]["gitVersion"])')"
if [[ ! "$server_version" =~ ^v1\.36\. ]]; then
  echo "Cette matrice Strimzi/CNPG cible Kubernetes 1.36.x, serveur détecté : $server_version" >&2
  exit 1
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

echo "1/4 — Namespace opérateur"
kube create namespace "$STRIMZI_NAMESPACE" --dry-run=client -o yaml | kube apply -f -

echo "2/4 — CRD Strimzi ${STRIMZI_VERSION}"
curl --fail --location --retry 3 --retry-delay 2 "$CRDS_URL" --output "$tmp_dir/strimzi-crds.yaml"
printf '%s  %s\n' "$CRDS_SHA256" "$tmp_dir/strimzi-crds.yaml" | sha256sum --check
kube apply --server-side -f "$tmp_dir/strimzi-crds.yaml"
kube wait --for=condition=Established --timeout=240s \
  crd/kafkas.kafka.strimzi.io \
  crd/kafkanodepools.kafka.strimzi.io \
  crd/kafkatopics.kafka.strimzi.io \
  crd/kafkausers.kafka.strimzi.io

echo "3/4 — Manifeste du Cluster Operator"
curl --fail --location --retry 3 --retry-delay 2 "$OPERATOR_URL" --output "$tmp_dir/strimzi-operator.yaml"
printf '%s  %s\n' "$OPERATOR_SHA256" "$tmp_dir/strimzi-operator.yaml" | sha256sum --check
sed -i 's/myproject/pme-messaging/g' "$tmp_dir/strimzi-operator.yaml"

python3 - "$tmp_dir/strimzi-operator.yaml" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
content = path.read_text(encoding="utf-8")
replacements = {
    "quay.io/strimzi/operator:1.3.1": "quay.io/strimzi/operator:1.3.1@sha256:55f43849559a0d151be473c588c89e9d72649ecadf088c8b9d92d37654a5e5eb",
    "quay.io/strimzi/kafka:1.3.1-kafka-4.2.0": "quay.io/strimzi/kafka:1.3.1-kafka-4.2.0@sha256:c2b26f919ec8034e826b9862c5c07da774e8fe7f6827ac294dc09fb3d46caa64",
    "quay.io/strimzi/kafka:1.3.1-kafka-4.2.1": "quay.io/strimzi/kafka:1.3.1-kafka-4.2.1@sha256:dee931ec46564fab565d9f53cc99b1c7d3c9ddcc704d0b9f61e1dad0e8fe5979",
    "quay.io/strimzi/kafka:1.3.1-kafka-4.2.2": "quay.io/strimzi/kafka:1.3.1-kafka-4.2.2@sha256:e7ef32e74b35769e34b98d7daa24b100fe7d5506a206da6f8dd4eb84c79ca498",
    "quay.io/strimzi/kafka:1.3.1-kafka-4.3.0": "quay.io/strimzi/kafka:1.3.1-kafka-4.3.0@sha256:733ebf3c0bd77a3e79108baacafe4f098d08d04c173d5b1d04060d10865419d7",
    "quay.io/strimzi/kafka:1.3.1-kafka-4.3.1": "quay.io/strimzi/kafka:1.3.1-kafka-4.3.1@sha256:3d3bd43298d606299a2ede84ffe926606d8f1ef90f32982429e0a32a8e91d85a",
    "quay.io/strimzi/kafka:1.3.1-kafka-4.3.2": "quay.io/strimzi/kafka:1.3.1-kafka-4.3.2@sha256:9cea505e434a53cea40941d2c6e9aa5896792fe9c9380feb1d7adea3867a3a0b",
    "quay.io/strimzi/kafka-bridge:1.2.1": "quay.io/strimzi/kafka-bridge:1.2.1@sha256:4597700f87ab33b7768863728730bc2eb68a0d7fa9633ab2a4cebb3a2730cfa9",
    "quay.io/strimzi/buildah:1.3.1": "quay.io/strimzi/buildah:1.3.1@sha256:7a2f75ee2a66b5cd83ebadf9be5efdf452e31cf006714e8f46f8ce16b3806b98",
    "quay.io/strimzi/maven-builder:1.3.1": "quay.io/strimzi/maven-builder:1.3.1@sha256:ce67465a4df0fa0a684e64962d6d4fff0b767636ae18e2ee7834bba14f5e4813",
}
for source, target in sorted(replacements.items(), key=lambda item: len(item[0]), reverse=True):
    content = content.replace(source, target)

unlocked = [
    line.strip() for line in content.splitlines()
    if "quay.io/strimzi/" in line and "@sha256:" not in line
]
if unlocked:
    raise SystemExit("Images Strimzi non verrouillées : " + " | ".join(unlocked[:10]))
path.write_text(content, encoding="utf-8")
print("Images Strimzi verrouillées par digest OCI : contrôleurs, Kafka et outils auxiliaires.")
PY

echo "4/4 — Application du Cluster Operator"
kube apply --server-side -f "$tmp_dir/strimzi-operator.yaml"
kube rollout status --namespace "$STRIMZI_NAMESPACE" deployment/strimzi-cluster-operator --timeout=300s
echo "Strimzi ${STRIMZI_VERSION} est installé. Aucun cluster Kafka, listener externe, PVC ou utilisateur n'a été créé."
echo "Étape suivante : vérifier pme-ha-block puis lire docs/31-kafka-ha-strimzi.md."
