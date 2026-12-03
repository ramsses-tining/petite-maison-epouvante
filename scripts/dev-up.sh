#!/usr/bin/env bash
# Prépare les secrets locaux et les URL publiques propres au Codespace,
# puis démarre la boutique et la supervision.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3 est requis pour générer les secrets locaux." >&2
  exit 1
fi

if [[ ! -f .env ]]; then
  cp .env.example .env
fi
chmod 600 .env

ensure_secret() {
  local key="$1"
  local current
  current="$(grep -m1 "^${key}=" .env | cut -d= -f2- || true)"
  if [[ -n "$current" ]]; then
    return
  fi

  local generated temporary
  generated="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
  temporary="$(mktemp)"
  if grep -q "^${key}=" .env; then
    awk -v key="$key" -v value="$generated" '
      BEGIN { FS = OFS = "=" }
      $1 == key { print key, value; replaced = 1; next }
      { print }
      END { if (!replaced) print key, value }
    ' .env > "$temporary"
  else
    cat .env > "$temporary"
    printf '%s=%s\n' "$key" "$generated" >> "$temporary"
  fi
  mv "$temporary" .env
  chmod 600 .env
  echo "Secret local créé : $key"
}

set_env_value() {
  local key="$1"
  local value="$2"
  local temporary
  temporary="$(mktemp)"
  awk -v key="$key" -v value="$value" '
    BEGIN { FS = OFS = "=" }
    $1 == key { print key, value; replaced = 1; next }
    { print }
    END { if (!replaced) print key, value }
  ' .env > "$temporary"
  mv "$temporary" .env
  chmod 600 .env
}
ensure_secret POSTGRES_PASSWORD
ensure_secret KEYCLOAK_ADMIN_PASSWORD
ensure_secret POSTGRES_EXPORTER_PASSWORD
ensure_secret GRAFANA_ADMIN_PASSWORD

if [[ "${CODESPACES:-false}" == "true" ]]; then
  : "${CODESPACE_NAME:?La variable CODESPACE_NAME est absente. Lance ce script depuis un Codespace.}"
  : "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:?Le domaine de transfert Codespaces est absent.}"

  domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
  if [[ ! "$domain" =~ ^[A-Za-z0-9.-]+$ ]]; then
    echo "Le domaine de transfert Codespaces a un format inattendu." >&2
    exit 1
  fi

  export KEYCLOAK_PUBLIC_URL="https://$CODESPACE_NAME-8081.$domain"
  export FRONTEND_PUBLIC_URL="https://$CODESPACE_NAME-5173.$domain"
  export API_PUBLIC_URL="https://$CODESPACE_NAME-8000.$domain"
  set_env_value KEYCLOAK_PUBLIC_URL "$KEYCLOAK_PUBLIC_URL"
  set_env_value FRONTEND_PUBLIC_URL "$FRONTEND_PUBLIC_URL"
  set_env_value API_PUBLIC_URL "$API_PUBLIC_URL"

  echo "URL publiques calculées pour ce Codespace :"
  printf '  Boutique : %s\n' "$FRONTEND_PUBLIC_URL"
  printf '  API      : %s\n' "$API_PUBLIC_URL"
  printf '  Keycloak : %s\n' "$KEYCLOAK_PUBLIC_URL"
else
  echo "Environnement local détecté : les URL localhost de .env et de Compose seront utilisées."
fi

docker compose --profile observability config --quiet
docker compose --profile observability up --build --detach

echo
echo "Démarrage demandé. Contrôle les services avec :"
echo "  docker compose --profile observability ps"
echo
echo "Les URL exactes de redirection du client Keycloak pme-web sont configurées"
echo "automatiquement avant le démarrage de l'API et de la boutique."
