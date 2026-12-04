#!/usr/bin/env bash
# Démarre la boutique avec authentification TLS mutuelle entre l'API et PostgreSQL.
# Les services d'observabilité sont désactivés dans ce profil de démonstration :
# postgres_exporter n'a pas encore son propre certificat client.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"

bash scripts/generate-mtls-certs.sh

export COMPOSE_FILE="compose.yaml:compose.mtls.yaml"
export PME_WITHOUT_OBSERVABILITY=true

bash scripts/dev-up.sh

echo
echo "Profil mTLS actif : l'API vérifie le certificat serveur PostgreSQL et présente un certificat client."
echo "Vérifie le chiffrement avec : bash scripts/test-postgres-mtls.sh"
