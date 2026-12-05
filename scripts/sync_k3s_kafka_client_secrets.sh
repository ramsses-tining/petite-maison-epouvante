#!/usr/bin/env bash
# Copie les seuls secrets Kafka clients nécessaires de pme-messaging vers pme-app.
# Aucun mot de passe ni Secret généré n'est stocké dans le dépôt.
set -Eeuo pipefail
umask 077
set +x

for command in kubectl python3; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "Commande requise absente : $command" >&2
    exit 1
  }
done

SOURCE_NAMESPACE="${KAFKA_SOURCE_NAMESPACE:-pme-messaging}"
TARGET_NAMESPACE="${KAFKA_TARGET_NAMESPACE:-pme-app}"
KAFKA_CLUSTER_NAME="${KAFKA_CLUSTER_NAME:-pme-kafka}"
KAFKA_READY_TIMEOUT="${KAFKA_READY_TIMEOUT:-900s}"
: "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le contexte du cluster HA approuvé.}"

kube() {
  command kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

if [[ "$SOURCE_NAMESPACE" == "$TARGET_NAMESPACE" ]]; then
  echo "Les secrets Strimzi doivent être copiés vers un namespace client distinct." >&2
  exit 1
fi

ROOT_DIR="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"

echo "1/4 — Namespace et configuration client non sensible"
kube apply -k deploy/k3s/kafka-clients

echo "2/4 — Attente du cluster et des KafkaUser Strimzi"
kube wait --namespace "$SOURCE_NAMESPACE" --for=condition=Ready "kafka/$KAFKA_CLUSTER_NAME" --timeout="$KAFKA_READY_TIMEOUT"
kube wait --namespace "$SOURCE_NAMESPACE" --for=condition=Ready kafkauser/pme-outbox-relay --timeout="$KAFKA_READY_TIMEOUT"
kube wait --namespace "$SOURCE_NAMESPACE" --for=condition=Ready kafkauser/pme-order-audit-consumer --timeout="$KAFKA_READY_TIMEOUT"

tmp_dir="$(mktemp -d)"
trap 'rm -rf "$tmp_dir"' EXIT

decode_secret_key() {
  local secret_name="$1"
  local key_name="$2"
  local destination="$3"
  kube get secret "$secret_name" --namespace "$SOURCE_NAMESPACE" --output json |
    python3 -c '
import base64
import json
import sys
from pathlib import Path

secret = json.load(sys.stdin)
key = sys.argv[1]
encoded = secret.get("data", {}).get(key)
if not encoded:
    raise SystemExit(f"Clé requise absente du Secret source : {key}")
try:
    value = base64.b64decode(encoded, validate=True)
except (ValueError, TypeError) as exc:
    raise SystemExit(f"Clé Secret source invalide : {key}") from exc
if not value:
    raise SystemExit(f"Clé Secret source vide : {key}")
Path(sys.argv[2]).write_bytes(value)
' "$key_name" "$destination"
}

echo "3/4 — Lecture temporaire et validation locale des clés"
decode_secret_key "$KAFKA_CLUSTER_NAME-cluster-ca-cert" "ca.crt" "$tmp_dir/ca.crt"
python3 - "$tmp_dir/ca.crt" <<'PY'
import ssl
import sys

try:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cafile=sys.argv[1])
except (OSError, ssl.SSLError, ValueError) as exc:
    raise SystemExit("Le certificat CA Strimzi est invalide ou illisible.") from exc
print("Certificat CA Strimzi chargé et vérifié localement.")
PY

decode_secret_key "pme-outbox-relay" "password" "$tmp_dir/outbox-password"
decode_secret_key "pme-order-audit-consumer" "password" "$tmp_dir/consumer-password"
python3 - "$tmp_dir/outbox-password" "$tmp_dir/consumer-password" <<'PY'
from pathlib import Path
import sys

for filename in sys.argv[1:]:
    try:
        value = Path(filename).read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise SystemExit("Un mot de passe Kafka n'est pas lisible en UTF-8.") from exc
    if not value.rstrip("\r\n"):
        raise SystemExit("Un mot de passe Kafka est vide.")
print("Les deux mots de passe SCRAM sont lisibles ; aucune valeur n'est affichée.")
PY

echo "4/4 — Création/mise à jour des Secrets dans le namespace client"
kube create secret generic pme-kafka-cluster-ca --namespace "$TARGET_NAMESPACE" --from-file=ca.crt="$tmp_dir/ca.crt" --dry-run=client --output yaml |
  kube apply --field-manager=pme-kafka-client-secrets --filename -
kube create secret generic pme-kafka-outbox-relay --namespace "$TARGET_NAMESPACE" --from-file=password="$tmp_dir/outbox-password" --dry-run=client --output yaml |
  kube apply --field-manager=pme-kafka-client-secrets --filename -
kube create secret generic pme-kafka-order-audit-consumer --namespace "$TARGET_NAMESPACE" --from-file=password="$tmp_dir/consumer-password" --dry-run=client --output yaml |
  kube apply --field-manager=pme-kafka-client-secrets --filename -

echo "Secrets de connexion Kafka configurés dans le namespace $TARGET_NAMESPACE."
echo "Les Deployments workers doivent monter le CA et le Secret utilisateur en lecture seule (voir docs/32-kafka-clients-tls-scram.md)."
