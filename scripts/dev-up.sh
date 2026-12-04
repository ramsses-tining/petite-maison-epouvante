#!/usr/bin/env bash
# Prépare les secrets locaux et les URL publiques propres au Codespace,
# configure OIDC, démarre les services et initialise le schéma et les données.
# Dans Codespaces, le certificat HTTPS est géré par le proxy GitHub ; aucun certificat
# ni clé TLS n'est créé ou stocké dans ce dépôt.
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

# Le profil mTLS de démonstration n'active pas encore postgres_exporter.
COMPOSE_PROFILE_ARGS=(--profile observability)
if [[ "${PME_WITHOUT_OBSERVABILITY:-false}" == "true" ]]; then
  COMPOSE_PROFILE_ARGS=()
fi

if [[ "${CODESPACES:-false}" == "true" || -n "${CODESPACE_NAME:-}" ]]; then
  # Ensure Compose passes the Codespaces context to the Keycloak client provisioner,
  # including environments where CODESPACE_NAME is set but CODESPACES is not.
  export CODESPACES=true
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

docker compose "${COMPOSE_PROFILE_ARGS[@]}" config --quiet

# Démarrer Keycloak d'abord, puis forcer le provisionneur ponctuel à recalculer
# et enregistrer l'origine du Codespace courant, même s'il avait déjà réussi
# lors d'un démarrage précédent avec une autre URL publique.
docker compose "${COMPOSE_PROFILE_ARGS[@]}" up --detach keycloak
docker compose "${COMPOSE_PROFILE_ARGS[@]}" up --build --detach --force-recreate keycloak-client-config

config_container="$(docker compose "${COMPOSE_PROFILE_ARGS[@]}" ps --all --quiet keycloak-client-config | head -n 1)"
if [[ -z "$config_container" ]]; then
  echo "Le conteneur de provisionnement Keycloak est introuvable." >&2
  exit 1
fi

config_status=""
for attempt in {1..90}; do
  config_status="$(docker inspect --format '{{.State.Status}}' "$config_container" 2>/dev/null || true)"
  if [[ "$config_status" == "exited" ]]; then
    break
  fi
  sleep 1
done

config_exit_code="$(docker inspect --format '{{.State.ExitCode}}' "$config_container" 2>/dev/null || true)"
if [[ "$config_status" != "exited" || "$config_exit_code" != "0" ]]; then
  echo "Le provisionnement Keycloak a échoué ou n'a pas terminé correctement." >&2
  docker compose "${COMPOSE_PROFILE_ARGS[@]}" logs --no-color keycloak-client-config >&2 || true
  exit 1
fi

# Le client OIDC est désormais configuré ; on peut démarrer le reste de la pile.
docker compose "${COMPOSE_PROFILE_ARGS[@]}" up --build --detach

# Attendre la readiness réelle de FastAPI avant toute opération sur le schéma.
# Le healthcheck /ready confirme que l'API peut joindre PostgreSQL.
api_container="$(docker compose ps --all --quiet api | head -n 1)"
if [[ -z "$api_container" ]]; then
  echo "Le conteneur de l'API est introuvable après le démarrage." >&2
  exit 1
fi

api_health=""
for attempt in {1..120}; do
  api_health="$(docker inspect --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}{{.State.Status}}{{end}}' "$api_container" 2>/dev/null || true)"
  if [[ "$api_health" == "healthy" ]]; then
    break
  fi
  if [[ "$api_health" == "unhealthy" || "$api_health" == "exited" || "$api_health" == "dead" ]]; then
    echo "L'API n'est pas saine (état : $api_health)." >&2
    docker compose logs --tail=100 api db >&2 || true
    exit 1
  fi
  sleep 2
done

if [[ "$api_health" != "healthy" ]]; then
  echo "L'API n'est pas devenue saine dans le délai prévu (état : $api_health)." >&2
  docker compose logs --tail=100 api db >&2 || true
  exit 1
fi

# Initialiser automatiquement la base à chaque démarrage.
# Alembic applique uniquement les migrations manquantes ; le seed ajoute
# uniquement les données absentes et ne réinitialise jamais les stocks existants.
echo "Application des migrations PostgreSQL…"
if ! docker compose exec -T api alembic upgrade head; then
  echo "Échec des migrations Alembic." >&2
  docker compose logs --tail=100 api db >&2 || true
  exit 1
fi

echo "Vérification des données de démonstration…"
if ! docker compose exec -T api python -m app.seed_demo; then
  echo "Échec de l'initialisation des données de démonstration." >&2
  docker compose logs --tail=100 api db >&2 || true
  exit 1
fi

echo
echo "Démarrage terminé. Contrôle les services avec :"
echo "  docker compose ps"
echo
echo "Les migrations PostgreSQL et les données de démonstration sont à jour."
echo "Les URL exactes des clients Keycloak ont été configurées avant le démarrage."
