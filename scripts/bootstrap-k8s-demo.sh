#!/usr/bin/env bash
# Prépare uniquement les secrets et ConfigMaps du laboratoire Kubernetes PME.
# Le script refuse tout contexte autre que kind, k3d ou minikube afin d'éviter
# une création accidentelle de ressources sur un cluster distant ou payant.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

NAMESPACE="pme-demo"
EDGE_LOCAL_PORT="${PME_EDGE_PORT:-18765}"
EDGE_TLS_LOCAL_PORT=18443
PME_LOCAL_HTTPS="${PME_LOCAL_HTTPS:-false}"
if [[ "$PME_LOCAL_HTTPS" != "true" && "$PME_LOCAL_HTTPS" != "false" ]]; then
  echo "PME_LOCAL_HTTPS doit valoir true ou false." >&2
  exit 2
fi
if [[ ! "$EDGE_LOCAL_PORT" =~ ^[1-9][0-9]{3,4}$ ]] || (( EDGE_LOCAL_PORT < 1024 || EDGE_LOCAL_PORT > 65535 )); then
  echo "PME_EDGE_PORT doit être un port TCP entre 1024 et 65535 (valeur reçue : $EDGE_LOCAL_PORT)." >&2
  exit 2
fi
SECRET_FILE="$ROOT_DIR/.local/k8s-demo-secrets.env"

for command_name in kubectl openssl python3; do
  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "Commande requise introuvable : $command_name" >&2
    exit 1
  fi
done

if [[ -n "${KUBE_CONTEXT-}" ]]; then
  context="$KUBE_CONTEXT"
  kubectl_context_args=(--context "$context")
else
  context="$(kubectl config current-context)"
  kubectl_context_args=()
fi
case "$context" in
  kind-*|k3d-*|minikube)
    ;;
  *)
    echo "Contexte Kubernetes refusé : $context" >&2
    echo "Utilise uniquement un cluster local jetable (kind, k3d ou minikube)." >&2
    exit 1
    ;;
esac

if [[ -n "${CODESPACE_NAME:-}" && -n "${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-}" ]]; then
  domain="$GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN"
  if [[ ! "$domain" =~ ^[A-Za-z0-9.-]+$ ]]; then
    echo "Le domaine de transfert Codespaces a un format inattendu." >&2
    exit 1
  fi
  KEYCLOAK_PUBLIC_URL="https://${CODESPACE_NAME}-${EDGE_LOCAL_PORT}.${domain}"
  KEYCLOAK_ADMIN_URL="https://${CODESPACE_NAME}-8081.${domain}"
  FRONTEND_PUBLIC_URL="https://${CODESPACE_NAME}-${EDGE_LOCAL_PORT}.${domain}"
  API_PUBLIC_URL="https://${CODESPACE_NAME}-8000.${domain}"
  CODESPACES_VALUE="true"
else
  if [[ "$PME_LOCAL_HTTPS" == "true" ]]; then
    KEYCLOAK_PUBLIC_URL="https://localhost:${EDGE_TLS_LOCAL_PORT}"
    KEYCLOAK_ADMIN_URL="http://localhost:8081"
    FRONTEND_PUBLIC_URL="https://localhost:${EDGE_TLS_LOCAL_PORT}"
    API_PUBLIC_URL="https://localhost:${EDGE_TLS_LOCAL_PORT}"
  else
    KEYCLOAK_PUBLIC_URL="http://localhost:${EDGE_LOCAL_PORT}"
    KEYCLOAK_ADMIN_URL="http://localhost:8081"
    FRONTEND_PUBLIC_URL="http://localhost:${EDGE_LOCAL_PORT}"
    API_PUBLIC_URL="http://localhost:8000"
  fi
  CODESPACES_VALUE="false"
fi

mkdir -p "$ROOT_DIR/.local"
chmod 700 "$ROOT_DIR/.local"

if [[ ! -f "$SECRET_FILE" ]]; then
  umask 077
  {
    printf 'POSTGRES_PASSWORD=%s\n' "$(openssl rand -hex 32)"
    printf 'KEYCLOAK_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 32)"
    printf 'GRAFANA_ADMIN_PASSWORD=%s\n' "$(openssl rand -hex 32)"
  } > "$SECRET_FILE"
  chmod 600 "$SECRET_FILE"
fi

# Compléter les secrets locaux manquants sans faire tourner ceux déjà utilisés.
for secret_name in POSTGRES_EXPORTER_PASSWORD PME_CUSTOMER_PASSWORD PME_ADMIN_PASSWORD; do
  if ! grep -q "^${secret_name}=." "$SECRET_FILE"; then
    umask 077
    printf '%s=%s\n' "$secret_name" "$(openssl rand -hex 32)" >> "$SECRET_FILE"
  fi
done
chmod 600 "$SECRET_FILE"

if ! grep -q '^POSTGRES_PASSWORD=.' "$SECRET_FILE" \
  || ! grep -q '^KEYCLOAK_ADMIN_PASSWORD=.' "$SECRET_FILE" \
  || ! grep -q '^GRAFANA_ADMIN_PASSWORD=.' "$SECRET_FILE" \
  || ! grep -q '^POSTGRES_EXPORTER_PASSWORD=.' "$SECRET_FILE" \
  || ! grep -q '^PME_CUSTOMER_PASSWORD=.' "$SECRET_FILE" \
  || ! grep -q '^PME_ADMIN_PASSWORD=.' "$SECRET_FILE"; then
  echo "Le fichier de secrets local est incomplet : $SECRET_FILE" >&2
  exit 1
fi


kubectl "${kubectl_context_args[@]}" apply -f - <<EOF
apiVersion: v1
kind: Namespace
metadata:
  name: ${NAMESPACE}
EOF

kubectl "${kubectl_context_args[@]}" create secret generic pme-demo-secrets \
  --namespace "$NAMESPACE" \
  --from-env-file="$SECRET_FILE" \
  --dry-run=client \
  -o yaml | kubectl "${kubectl_context_args[@]}" apply -f -

kubectl "${kubectl_context_args[@]}" create configmap pme-public-urls \
  --namespace "$NAMESPACE" \
  --from-literal="KEYCLOAK_PUBLIC_URL=$KEYCLOAK_PUBLIC_URL" \
  --from-literal="KEYCLOAK_ADMIN_URL=$KEYCLOAK_ADMIN_URL" \
  --from-literal="FRONTEND_PUBLIC_URL=$FRONTEND_PUBLIC_URL" \
  --from-literal="API_PUBLIC_URL=$API_PUBLIC_URL" \
  --from-literal="CODESPACES=$CODESPACES_VALUE" \
  --dry-run=client \
  -o yaml | kubectl "${kubectl_context_args[@]}" apply -f -

kubectl "${kubectl_context_args[@]}" create configmap pme-keycloak-realm \
  --namespace "$NAMESPACE" \
  --from-file=realm-pme.json=infra/keycloak/realm-pme.json \
  --dry-run=client \
  -o yaml | kubectl "${kubectl_context_args[@]}" apply -f -

kubectl "${kubectl_context_args[@]}" create configmap pme-grafana-dashboards \
  --namespace "$NAMESPACE" \
  --from-file=infra/observability/grafana/dashboards \
  --dry-run=client \
  -o yaml | kubectl "${kubectl_context_args[@]}" apply -f -

echo "Configuration de démonstration préparée sur le contexte local : $context"
echo "Namespace : $NAMESPACE"
if [[ "$PME_LOCAL_HTTPS" == "true" ]]; then
  echo "Boutique HTTPS via Traefik : $FRONTEND_PUBLIC_URL"
  echo "Redirection HTTP : http://localhost:${EDGE_LOCAL_PORT} -> HTTPS"
else
  echo "Boutique / OIDC via Traefik (port privé ${EDGE_LOCAL_PORT}) : $FRONTEND_PUBLIC_URL"
fi
echo "OIDC public : $KEYCLOAK_PUBLIC_URL (realm pme uniquement via Traefik)"
echo "Console Keycloak privée : $KEYCLOAK_ADMIN_URL (port 8081, aucune route publique Traefik)."
echo "Grafana : http://localhost:3000 (après port-forward)"
echo "Secrets conservés localement dans .local/k8s-demo-secrets.env (chmod 600)."
echo "Aucun déploiement, serveur ou cluster distant n'a été créé par ce script."
