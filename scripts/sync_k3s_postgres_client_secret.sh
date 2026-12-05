#!/usr/bin/env bash
# Copie le seul Secret applicatif PostgreSQL de pme-data vers pme-app.
# Les valeurs passent par des fichiers temporaires 0600 et ne sont jamais affichées.
set -Eeuo pipefail
umask 077
set +x

for command in kubectl python3; do
  command -v "$command" >/dev/null 2>&1 || {
    echo "Commande requise absente : $command" >&2
    exit 1
  }
done

: "\${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT avec le contexte du cluster HA approuvé.}"
SOURCE_NAMESPACE="\${POSTGRES_SOURCE_NAMESPACE:-pme-data}"
TARGET_NAMESPACE="\${POSTGRES_TARGET_NAMESPACE:-pme-app}"
SOURCE_SECRET="\${POSTGRES_SOURCE_SECRET:-pme-postgres-app}"
TARGET_SECRET="\${POSTGRES_TARGET_SECRET:-pme-postgres-app}"

if [[ "$SOURCE_NAMESPACE" == "$TARGET_NAMESPACE" ]]; then
  echo "Le Secret PostgreSQL doit être copié vers un namespace applicatif distinct." >&2
  exit 1
fi

kube() {
  kubectl --context "$PME_KUBE_CONTEXT" "$@"
}

ROOT_DIR="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"

echo "1/3 — Préparation du namespace pme-app et de la configuration Kafka non sensible"
kube apply -k deploy/k3s/kafka-clients

tmp_dir="$(mktemp -d)"
chmod 700 "$tmp_dir"
trap 'rm -rf "$tmp_dir"' EXIT

decode_secret_key() {
  local key_name="$1"
  local destination="$2"

  kube get secret "$SOURCE_SECRET" --namespace "$SOURCE_NAMESPACE" --output json |
    python3 -c '
import base64
import json
import re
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
if key == "username":
    username = value.decode("utf-8")
    if not re.fullmatch(r"[a-z_][a-z0-9_]{0,62}", username):
        raise SystemExit("Le nom du rôle PostgreSQL ne respecte pas le format attendu.")
Path(sys.argv[2]).write_bytes(value)
' "$key_name" "$destination"
}

echo "2/3 — Lecture temporaire et validation des deux clés PostgreSQL"
decode_secret_key username "$tmp_dir/username"
decode_secret_key password "$tmp_dir/password"
python3 - "$tmp_dir/username" "$tmp_dir/password" <<'PY'
from pathlib import Path
import sys

username = Path(sys.argv[1]).read_text(encoding="utf-8")
password = Path(sys.argv[2]).read_bytes()
if not username or not password:
    raise SystemExit("Le Secret PostgreSQL est incomplet.")
print("Les deux clés PostgreSQL sont présentes ; aucune valeur n'est affichée.")
PY

echo "3/3 — Création/mise à jour du Secret cible depuis des fichiers"
kube create secret generic "$TARGET_SECRET" \
  --namespace "$TARGET_NAMESPACE" \
  --from-file=username="$tmp_dir/username" \
  --from-file=password="$tmp_dir/password" \
  --dry-run=client \
  --output yaml |
  kube apply --field-manager=pme-postgres-client-secret --filename -

echo "Secret PostgreSQL client synchronisé dans $TARGET_NAMESPACE."
