#!/usr/bin/env bash
# Installe cert-manager, CloudNativePG et Barman Cloud sur un cluster K3s 1.36.
# Les manifestes upstream sont versionnés ou vérifiés par SHA-256 avant application.
# Ce script ne crée PAS de CSI, StorageClass, bucket, secrets, ni cluster PostgreSQL.
set -Eeuo pipefail

: "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le nom exact du contexte K3s HA approuvé.}"

kube() {
  command kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

readonly CNPG_COMMIT="30cca36d32328a78dc96c51db966ce629d5b72db"
readonly CNPG_VERSION="1.30.2"
readonly CNPG_IMAGE="ghcr.io/cloudnative-pg/cloudnative-pg:1.30.2@sha256:f96f6be3d81ec93819b443c665c575c609342fca840df90d4d87dae314a5b913"

readonly CERT_MANAGER_VERSION="v1.21.3"
readonly CERT_MANAGER_URL="https://github.com/cert-manager/cert-manager/releases/download/v1.21.3/cert-manager.yaml"
readonly CERT_MANAGER_SHA256="c04a51295adda2b1a775146751f973e787190778c7f35180861d9678876e5c74"

readonly BARMAN_VERSION="v0.16.0"
readonly BARMAN_URL="https://github.com/cloudnative-pg/plugin-barman-cloud/releases/download/v0.16.0/manifest.yaml"
readonly BARMAN_SHA256="aee614683892dd4b44ff9f7afaca55254f1c28de17abbaa0552bf2e1228f7155"
readonly BARMAN_IMAGE="ghcr.io/cloudnative-pg/plugin-barman-cloud:v0.16.0@sha256:6404a416718bd7aad943c67a25a7bb20d0558b43edfeab0bf167f013ca435882"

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
  echo "Ce lot cible Kubernetes 1.36 (K3s 1.36.x), serveur détecté : $server_version" >&2
  exit 1
fi

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

echo "1/3 — cert-manager ${CERT_MANAGER_VERSION}"
curl --fail --location --retry 3 --retry-delay 2 "$CERT_MANAGER_URL" \
  --output "$tmp_dir/cert-manager.yaml"
printf '%s  %s\n' "$CERT_MANAGER_SHA256" "$tmp_dir/cert-manager.yaml" | sha256sum --check
kube apply --server-side -f "$tmp_dir/cert-manager.yaml"
for deployment in cert-manager cert-manager-cainjector cert-manager-webhook; do
  kube rollout status --namespace cert-manager "deployment/$deployment" --timeout=300s
done
kube wait --for=condition=Established --timeout=180s \
  crd/certificates.cert-manager.io crd/issuers.cert-manager.io

echo "2/3 — CloudNativePG ${CNPG_VERSION}"
cnpg_url="https://raw.githubusercontent.com/cloudnative-pg/cloudnative-pg/${CNPG_COMMIT}/releases/cnpg-${CNPG_VERSION}.yaml"
curl --fail --location --retry 3 --retry-delay 2 "$cnpg_url" \
  --output "$tmp_dir/cloudnative-pg.yaml"

# L'URL est ancrée sur le commit du tag v1.30.2 ; l'image est épinglée sur son digest OCI.
grep -Fq "ghcr.io/cloudnative-pg/cloudnative-pg:${CNPG_VERSION}" "$tmp_dir/cloudnative-pg.yaml"
sed -i \
  "s#ghcr.io/cloudnative-pg/cloudnative-pg:${CNPG_VERSION}#${CNPG_IMAGE}#g" \
  "$tmp_dir/cloudnative-pg.yaml"
if grep -Eq 'image:.*cloudnative-pg:1\.30\.2([^@]|$)' "$tmp_dir/cloudnative-pg.yaml"; then
  echo "L'image CloudNativePG n'a pas été correctement verrouillée par digest." >&2
  exit 1
fi
kube apply --server-side -f "$tmp_dir/cloudnative-pg.yaml"
kube wait --for=condition=Established --timeout=180s \
  crd/clusters.postgresql.cnpg.io \
  crd/clusterimagecatalogs.postgresql.cnpg.io \
  crd/scheduledbackups.postgresql.cnpg.io
kube rollout status --namespace cnpg-system deployment/cnpg-controller-manager --timeout=300s

echo "3/3 — Barman Cloud Plugin ${BARMAN_VERSION}"
curl --fail --location --retry 3 --retry-delay 2 "$BARMAN_URL" \
  --output "$tmp_dir/barman-cloud.yaml"
printf '%s  %s\n' "$BARMAN_SHA256" "$tmp_dir/barman-cloud.yaml" | sha256sum --check

# Le manifeste est l'artefact officiel de release, vérifié par SHA-256.
# L'image du contrôleur est verrouillée par digest ; le sidecar reste celui
# embarqué dans ce même manifeste de release vérifié.
grep -Fq "ghcr.io/cloudnative-pg/plugin-barman-cloud:${BARMAN_VERSION}" "$tmp_dir/barman-cloud.yaml"
sed -i \
  "s#ghcr.io/cloudnative-pg/plugin-barman-cloud:${BARMAN_VERSION}#${BARMAN_IMAGE}#g" \
  "$tmp_dir/barman-cloud.yaml"
if grep -Fq "plugin-barman-cloud-testing:main" "$tmp_dir/barman-cloud.yaml"; then
  echo "Manifeste de développement détecté : le manifeste de release est requis." >&2
  exit 1
fi

kube apply --server-side -f "$tmp_dir/barman-cloud.yaml"
kube wait --for=condition=Established --timeout=180s crd/objectstores.barmancloud.cnpg.io
kube rollout status --namespace cnpg-system deployment/barman-cloud --timeout=300s

echo "Opérateurs prêts. Aucun cluster PostgreSQL, bucket, secret ou volume n'a été créé."
echo "Étapes suivantes : lire docs/30-postgresql-ha-cloudnativepg.md, renseigner les secrets,"
echo "vérifier la StorageClass pme-ha-block puis exécuter scripts/apply_k3s_postgres_ha.sh."
