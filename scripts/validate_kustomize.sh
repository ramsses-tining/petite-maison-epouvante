#!/usr/bin/env bash
# Télécharge Kustomize et Kubeconform à des versions fixes, puis vérifie leurs SHA-256.
set -Eeuo pipefail

TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT

CURL_HEADERS=(-H "Accept: application/octet-stream" -H "X-GitHub-Api-Version: 2022-11-28")
if [[ -n "${GITHUB_TOKEN:-}" ]]; then
  CURL_HEADERS+=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
fi

KUSTOMIZE_VERSION="5.8.3"
KUSTOMIZE_ARCHIVE="kustomize_v${KUSTOMIZE_VERSION}_linux_amd64.tar.gz"
KUSTOMIZE_SHA256="cb9e31198d3f63b44848bd0afc4c8efc56e6cfef9c93a4a39a211940e6decd61"
KUSTOMIZE_ASSET_ID="621661332"
KUSTOMIZE_API_URL="https://api.github.com/repos/kubernetes-sigs/kustomize/releases/assets/${KUSTOMIZE_ASSET_ID}"

curl --fail --location --retry 3 --retry-delay 2 "${CURL_HEADERS[@]}" "${KUSTOMIZE_API_URL}" --output "$TEMP_DIR/$KUSTOMIZE_ARCHIVE"
printf '%s  %s\n' "$KUSTOMIZE_SHA256" "$TEMP_DIR/$KUSTOMIZE_ARCHIVE" | sha256sum --check
tar -xzf "$TEMP_DIR/$KUSTOMIZE_ARCHIVE" -C "$TEMP_DIR"

test -x "$TEMP_DIR/kustomize"
"$TEMP_DIR/kustomize" version

"$TEMP_DIR/kustomize" build deploy/k8s/overlays/demo > "$TEMP_DIR/rendered.yaml"
"$TEMP_DIR/kustomize" build deploy/k8s/overlays/local > "$TEMP_DIR/rendered-local.yaml"
"$TEMP_DIR/kustomize" build deploy/k8s/overlays/local-https > "$TEMP_DIR/rendered-local-https.yaml"
"$TEMP_DIR/kustomize" build deploy/k8s/overlays/edge-production > "$TEMP_DIR/rendered-edge-production.yaml"

for expected_kind in Namespace ConfigMap StatefulSet Deployment Job Service; do
  if ! grep -Fq "kind: $expected_kind" "$TEMP_DIR/rendered.yaml"; then
    echo "Ressource Kubernetes attendue absente du rendu : $expected_kind" >&2
    exit 1
  fi
done

KUBECONFORM_VERSION="0.8.0"
KUBECONFORM_ARCHIVE="kubeconform-linux-amd64.tar.gz"
KUBECONFORM_SHA256="9bc2bffbf71f261128533edaf912153948b7ff238f9a531ae6d34466ec287883"
KUBECONFORM_ASSET_ID="438612666"
KUBECONFORM_API_URL="https://api.github.com/repos/yannh/kubeconform/releases/assets/${KUBECONFORM_ASSET_ID}"

curl --fail --location --retry 3 --retry-delay 2 "${CURL_HEADERS[@]}" "${KUBECONFORM_API_URL}" --output "$TEMP_DIR/$KUBECONFORM_ARCHIVE"
printf '%s  %s\n' "$KUBECONFORM_SHA256" "$TEMP_DIR/$KUBECONFORM_ARCHIVE" | sha256sum --check
tar -xzf "$TEMP_DIR/$KUBECONFORM_ARCHIVE" -C "$TEMP_DIR"

test -x "$TEMP_DIR/kubeconform"

# Retenter uniquement les erreurs réseau de téléchargement des schémas distants.
# Une erreur de validation de manifeste reste bloquante dès le premier passage.
KUBECONFORM_LOG="$TEMP_DIR/kubeconform.log"
run_kubeconform() {
  local attempt status
  for attempt in 1 2 3; do
    if "$TEMP_DIR/kubeconform" "$@" >"$KUBECONFORM_LOG" 2>&1; then
      cat "$KUBECONFORM_LOG"
      return 0
    else
      status=$?
    fi

    cat "$KUBECONFORM_LOG" >&2
    if ! grep -Eiq 'failed downloading schema|Get "https?://|TLS handshake|i/o timeout|connection reset|no such host|temporary failure in name resolution' "$KUBECONFORM_LOG"; then
      return "$status"
    fi

    if [[ "$attempt" -lt 3 ]]; then
      echo "Schéma Kubernetes distant inaccessible (tentative $attempt/3) ; nouvel essai ciblé." >&2
      sleep "$((attempt * 5))"
    fi
  done
  return "$status"
}
# Traefik ajoute des Middleware CRD : kubeconform valide les ressources natives
# et le contrôle dédié vérifie ensuite le contrat exact des objets Traefik.
run_kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version 1.36.0 "$TEMP_DIR/rendered.yaml"
run_kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version 1.36.0 "$TEMP_DIR/rendered-local.yaml"
run_kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version 1.36.0 "$TEMP_DIR/rendered-local-https.yaml"
run_kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version 1.36.0 "$TEMP_DIR/rendered-edge-production.yaml"

python3 - "$TEMP_DIR/rendered.yaml" "$TEMP_DIR/rendered-local.yaml" "$TEMP_DIR/rendered-local-https.yaml" <<'PY'
import sys
import yaml

def resources(path):
    with open(path, encoding="utf-8") as stream:
        return {
            (doc.get("kind"), doc.get("metadata", {}).get("name")): doc
            for doc in yaml.safe_load_all(stream)
            if isinstance(doc, dict)
        }

demo, local, local_https = map(resources, sys.argv[1:])
stateless = ("api", "frontend", "outbox-relay", "order-audit-consumer")
for profile, docs, replicas, role in (
    ("multi-node", demo, 2, "worker"),
    ("local", local, 1, "control-plane"),
    ("local-https", local_https, 1, "control-plane"),
):
    for (kind, name), obj in docs.items():
        if kind not in {"Deployment", "StatefulSet", "Job"}:
            continue
        pod_spec = obj.get("spec", {}).get("template", {}).get("spec", {})
        selector = pod_spec.get("nodeSelector", {})
        if selector.get("pme.io/role") != role:
            raise SystemExit(
                f"{profile}: {kind}/{name} doit cibler le rôle {role!r}, reçu {selector!r}."
            )
    for name in stateless:
        obj = docs.get(("Deployment", name))
        if obj is None:
            raise SystemExit(f"{profile}: Deployment/{name} absent.")
        actual = obj.get("spec", {}).get("replicas", 1)
        if actual != replicas:
            raise SystemExit(f"{profile}: Deployment/{name} replicas={actual}, attendu={replicas}.")
required = {
    ("StatefulSet", "postgres"),
    ("StatefulSet", "keycloak"),
    ("StatefulSet", "kafka"),
    ("Deployment", "prometheus"),
    ("Deployment", "grafana"),
    ("Deployment", "postgres-exporter"),
}
for profile, docs in (("multi-node", demo), ("local", local), ("local-https", local_https)):
    missing = required - set(docs)
    if missing:
        raise SystemExit(f"{profile}: composants obligatoires absents : {sorted(missing)}")
print("Profils Kubernetes multi-nœuds, local HTTP et local HTTPS : replicas, placement et composants validés.")
PY
python3 scripts/check_traefik_edge.py --demo "$TEMP_DIR/rendered.yaml" --production "$TEMP_DIR/rendered-edge-production.yaml" --local-https "$TEMP_DIR/rendered-local-https.yaml"

# La cible CNPG est validée séparément du StatefulSet PostgreSQL mono-instance du laboratoire.
"$TEMP_DIR/kustomize" build deploy/k3s/postgres-ha > "$TEMP_DIR/rendered-postgres-ha.yaml"
run_kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version 1.36.0 "$TEMP_DIR/rendered-postgres-ha.yaml"
"$TEMP_DIR/kustomize" build deploy/k3s/postgres-ha/recovery > "$TEMP_DIR/rendered-postgres-recovery.yaml"
run_kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version 1.36.0 "$TEMP_DIR/rendered-postgres-recovery.yaml"

# La cible Kafka/Strimzi utilise des CRD tierces : kubeconform ignore leur schema,
# tandis que le contrôle PyYAML vérifie les contraintes métiers du cluster.
"$TEMP_DIR/kustomize" build deploy/k3s/kafka-ha > "$TEMP_DIR/rendered-kafka-ha.yaml"
run_kubeconform -strict -summary -ignore-missing-schemas -kubernetes-version 1.36.0 "$TEMP_DIR/rendered-kafka-ha.yaml"
python3 scripts/check_k3s_kafka_ha.py
"$TEMP_DIR/kustomize" build deploy/k3s/kafka-clients > "$TEMP_DIR/rendered-kafka-clients.yaml"
run_kubeconform -strict -summary -kubernetes-version 1.36.0 "$TEMP_DIR/rendered-kafka-clients.yaml"
python3 scripts/check_k3s_kafka_clients.py
"$TEMP_DIR/kustomize" build deploy/k3s/app-runtime > "$TEMP_DIR/rendered-app-runtime.yaml"
run_kubeconform -strict -summary -kubernetes-version 1.36.0 "$TEMP_DIR/rendered-app-runtime.yaml"
python3 scripts/check_k3s_app_runtime.py
python3 scripts/check_k3s_context_safety.py
python3 scripts/check_k3s_local_resources.py "$TEMP_DIR/rendered-local.yaml"
bash -n scripts/k8s-host-platform.sh
bash -n scripts/test_k8s_host_platform.sh
bash scripts/test_k8s_host_platform.sh
python3 -m unittest discover -s scripts -p "test_check_k3s_ha_prerequisites.py" -v
python3 -m unittest discover -s scripts -p "test_check_k3s_csi_runtime.py" -v

python3 scripts/check_image_pins.py
python3 -m unittest discover -s scripts -p "test_update_k3s_monitoring_image_digests.py" -v
python3 scripts/check_k8s_storage.py
bash -n scripts/bootstrap-k8s-demo.sh
bash -n scripts/k8s-demo.sh
bash -n scripts/preflight_k3s_ha.sh
bash -n scripts/preflight_k3s_storage.sh
bash -n scripts/verify_k3s_storage_runtime.sh
bash -n scripts/install_k3s_kafka_operator.sh
bash -n scripts/install_k3s_data_operators.sh
bash -n scripts/preflight_k3s_kafka_ha.sh
bash -n scripts/apply_k3s_kafka_ha.sh
bash -n scripts/preflight_k3s_postgres_ha.sh
bash -n scripts/apply_k3s_postgres_ha.sh
bash -n scripts/sync_k3s_kafka_client_secrets.sh
bash -n scripts/sync_k3s_postgres_client_secret.sh
bash -n scripts/apply_k3s_app_runtime.sh
python3 -c 'from pathlib import Path; p=Path("deploy/k8s/base/provision-demo-users.py"); compile(p.read_text(encoding="utf-8"), str(p), "exec")'
python3 -m py_compile scripts/check_traefik_edge.py scripts/simulate_keycloak_failed_login.py

echo "Kustomize ${KUSTOMIZE_VERSION} et Kubeconform ${KUBECONFORM_VERSION} : rendu, schémas, routes Traefik, digests et PVC validés."
