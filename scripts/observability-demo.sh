#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f .env ]]; then
  echo "Le fichier .env est absent. Lance d'abord : bash scripts/dev-up.sh" >&2
  exit 1
fi

set -a
# Les secrets restent locaux dans .env : ne jamais les afficher ni les committer.
source .env
set +a

: "${POSTGRES_PASSWORD:?POSTGRES_PASSWORD manque dans .env}"
: "${KEYCLOAK_ADMIN_PASSWORD:?KEYCLOAK_ADMIN_PASSWORD manque dans .env}"
: "${GRAFANA_ADMIN_PASSWORD:?GRAFANA_ADMIN_PASSWORD manque dans .env}"

export API_BASE_URL="http://127.0.0.1:8000"
export PROMETHEUS_URL="http://127.0.0.1:9090"
export GRAFANA_URL="http://127.0.0.1:3000"
export KEYCLOAK_PUBLIC_URL="${KEYCLOAK_PUBLIC_URL:-http://127.0.0.1:8081}"

wait_url() {
  local url="$1"
  local label="$2"
  for attempt in {1..60}; do
    if curl --fail --silent "$url" >/dev/null; then
      printf '%s est prêt.\n' "$label"
      return 0
    fi
    sleep 2
  done
  printf '%s n'est pas devenu disponible : %s\n' "$label" "$url" >&2
  return 1
}

echo "Démarrage des services Kafka et observabilité sans supprimer les volumes…"
docker compose --profile kafka --profile observability up -d --wait

wait_url "$API_BASE_URL/ready" "FastAPI"
wait_url "$PROMETHEUS_URL/-/ready" "Prometheus"
wait_url "$GRAFANA_URL/api/health" "Grafana"

echo
echo "1/4 — Trafic catalogue, disponibilités et refus HTTP 401"
python3 scripts/load_observability_demo_data.py

echo
echo "2/4 — Publication Outbox, audit Kafka idempotent, doublon et DLQ"
PYTHONPATH="$ROOT_DIR/backend" \
POSTGRES_HOST=127.0.0.1 \
POSTGRES_PORT=5432 \
POSTGRES_DB="${POSTGRES_DB:-petite_maison}" \
POSTGRES_USER="${POSTGRES_USER:-pme_app}" \
POSTGRES_PASSWORD="$POSTGRES_PASSWORD" \
KAFKA_BOOTSTRAP_SERVERS=127.0.0.1:9092 \
KAFKA_CONSUMER_METRICS_URL=http://127.0.0.1:9109/metrics \
  uv run --project backend --locked --extra dev python scripts/test_kafka_order_flow.py

echo
echo "3/4 — Refus de connexion Keycloak avec un compte éphémère"
KEYCLOAK_PUBLIC_URL="$KEYCLOAK_PUBLIC_URL" \
KEYCLOAK_ADMIN_USERNAME="${KEYCLOAK_ADMIN_USERNAME:-admin}" \
KEYCLOAK_ADMIN_PASSWORD="$KEYCLOAK_ADMIN_PASSWORD" \
API_BASE_URL="$API_BASE_URL" \
PROMETHEUS_URL="$PROMETHEUS_URL" \
  uv run --project backend --locked --extra dev python scripts/simulate_keycloak_failed_login.py

echo
echo "4/4 — Validation des dashboards et requêtes PromQL"
GRAFANA_URL="$GRAFANA_URL" \
GRAFANA_ADMIN_PASSWORD="$GRAFANA_ADMIN_PASSWORD" \
PROMETHEUS_URL="$PROMETHEUS_URL" \
  python3 scripts/check_observability_stack.py

echo
echo "Scénario terminé. Grafana reste accessible sur le port 3000."
echo "Prometheus reste accessible sur le port 9090."
echo "Aucun volume ni aucune donnée métier de stock n'a été supprimé ou réinitialisé."
