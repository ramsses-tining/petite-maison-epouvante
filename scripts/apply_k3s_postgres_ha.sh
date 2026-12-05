#!/usr/bin/env bash
# Applique les ressources de données uniquement après préflight, secrets et stockage réels.
set -Eeuo pipefail

command -v kubectl >/dev/null 2>&1 || { echo "kubectl est requis." >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "python3 est requis." >&2; exit 1; }

script_dir="$(cd "$(dirname "\${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
cd "$repo_root"

bash scripts/preflight_k3s_postgres_ha.sh

if grep -R -n "REPLACE-BUCKET" deploy/k3s/postgres-ha --include='*.yaml'; then
  echo "Remplace d'abord REPLACE-BUCKET par le bucket réel dans object-stores.yaml." >&2
  exit 1
fi

require_secret_keys() {
  local name="$1"
  shift
  local json
  json="$(kubectl get secret "$name" --namespace pme-data -o json)" || {
    echo "Secret requis absent : pme-data/$name" >&2
    exit 1
  }
  python3 -c '
import json, sys
name, *keys = sys.argv[1:]
payload = json.load(sys.stdin)
data = payload.get("data", {})
missing = [key for key in keys if not data.get(key)]
if missing:
    missing_text = ", ".join(missing)
    raise SystemExit(f"Secret {name} incomplet ; clés absentes : {missing_text}")
print(f"Secret vérifié : {name}")
' "$name" "$@" <<<"$json"
}

require_secret_keys pme-postgres-app username password
require_secret_keys pme-postgres-s3-write ACCESS_KEY_ID ACCESS_SECRET_KEY
require_secret_keys pme-postgres-s3-read ACCESS_KEY_ID ACCESS_SECRET_KEY

kubectl apply -k deploy/k3s/postgres-ha

echo "Ressources PostgreSQL HA soumises."
echo "Surveille avec : kubectl get cluster,scheduledbackup,objectstore -n pme-data"
echo "Puis : kubectl cnpg status -n pme-data pme-postgres-ha"
echo "La réussite de l'application des YAML ne remplace pas un test de bascule ni une restauration."
