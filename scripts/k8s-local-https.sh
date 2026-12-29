#!/usr/bin/env bash
# Prépare le HTTPS local du laboratoire PME avec cert-manager et une CA privée.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
source "$ROOT_DIR/scripts/k8s-host-platform.sh"

CERT_MANAGER_VERSION="v1.22.0"
CERT_MANAGER_SHA256="31988d40b809e2a07393c3fbcb954601bc262fb50e2c6bfb394f8acf57a348fd"
CERT_MANAGER_URL="https://github.com/cert-manager/cert-manager/releases/download/${CERT_MANAGER_VERSION}/cert-manager.yaml"
NAMESPACE="pme-demo"
CA_DIR="$ROOT_DIR/.local/pki"
CA_KEY="$CA_DIR/pme-local-root-ca.key"
CA_CERT="$CA_DIR/pme-local-root-ca.crt"
MANIFEST_DIR="$ROOT_DIR/.local/cache"
CERT_MANAGER_MANIFEST="$MANIFEST_DIR/cert-manager-${CERT_MANAGER_VERSION}.yaml"

ACTION="${1:-}"
CONTEXT="${2:-}"
if [[ -z "$ACTION" || -z "$CONTEXT" ]]; then
  echo "Usage: bash scripts/k8s-local-https.sh {prepare|secret|wait} <kube-context>" >&2
  exit 2
fi
case "$CONTEXT" in
  kind-*|k3d-*|minikube) ;;
  *) echo "Contexte refusé pour le HTTPS local : $CONTEXT" >&2; exit 1 ;;
esac

kube() {
  kubectl --context "$CONTEXT" "$@"
}

ensure_local_ca() {
  command -v openssl >/dev/null 2>&1 || { echo "openssl est requis." >&2; exit 1; }
  mkdir -p "$CA_DIR"
  chmod 700 "$ROOT_DIR/.local" "$CA_DIR"

  if [[ -e "$CA_KEY" || -e "$CA_CERT" ]]; then
    if [[ ! -s "$CA_KEY" || ! -s "$CA_CERT" ]]; then
      echo "La CA locale est incomplète. Les fichiers existants sont conservés ; aucune rotation automatique n'est effectuée." >&2
      exit 1
    fi
    local key_modulus cert_modulus
    key_modulus="$(openssl rsa -in "$CA_KEY" -noout -modulus 2>/dev/null)"
    cert_modulus="$(openssl x509 -in "$CA_CERT" -noout -modulus 2>/dev/null)"
    [[ -n "$key_modulus" && "$key_modulus" == "$cert_modulus" ]] || {
      echo "La clé privée et le certificat de la CA locale ne correspondent pas." >&2
      exit 1
    }
    openssl x509 -in "$CA_CERT" -noout -checkend 86400 >/dev/null || {
      echo "Le certificat de la CA locale est expiré ou expire dans moins de 24 heures." >&2
      exit 1
    }
    openssl x509 -in "$CA_CERT" -noout -text | grep -q 'CA:TRUE' || {
      echo "Le certificat local ne porte pas la contrainte CA:TRUE." >&2
      exit 1
    }
  else
    local config
    config="$(mktemp "${TMPDIR:-/tmp}/pme-local-ca.XXXXXX")"
    trap 'rm -f "$config"' RETURN
    cat > "$config" <<'OPENSSL'
[req]
distinguished_name = req_dn
x509_extensions = v3_ca
prompt = no

[req_dn]
CN = PME Local Development Root CA

[v3_ca]
basicConstraints = critical,CA:true,pathlen:0
keyUsage = critical,keyCertSign,cRLSign
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always,issuer
OPENSSL
    umask 077
    openssl genrsa -out "$CA_KEY" 3072
    openssl req -x509 -new -sha256 -days 3650 -key "$CA_KEY" -out "$CA_CERT" -config "$config"
    chmod 600 "$CA_KEY"
    chmod 644 "$CA_CERT"
    rm -f "$config"
    trap - RETURN
    echo "CA locale créée dans .local/pki (clé privée non versionnée, permissions 0600)."
  fi
}

install_cert_manager() {
  command -v curl >/dev/null 2>&1 || { echo "curl est requis." >&2; exit 1; }
  command -v kubectl >/dev/null 2>&1 || { echo "kubectl est requis." >&2; exit 1; }
  mkdir -p "$MANIFEST_DIR"
  chmod 700 "$ROOT_DIR/.local" "$MANIFEST_DIR"

  if [[ ! -s "$CERT_MANAGER_MANIFEST" ]] || ! verify_sha256_file "$CERT_MANAGER_SHA256" "$CERT_MANAGER_MANIFEST"; then
    rm -f "$CERT_MANAGER_MANIFEST"
    echo "Téléchargement de cert-manager $CERT_MANAGER_VERSION (version et SHA-256 épinglés)."
    curl --fail --location --retry 3 --retry-delay 2 "$CERT_MANAGER_URL" --output "$CERT_MANAGER_MANIFEST"
  fi
  verify_sha256_file "$CERT_MANAGER_SHA256" "$CERT_MANAGER_MANIFEST" || {
    echo "Le manifeste cert-manager ne correspond pas au SHA-256 officiel attendu." >&2
    exit 1
  }

  kube apply -f "$CERT_MANAGER_MANIFEST"
  for crd in certificates.cert-manager.io issuers.cert-manager.io; do
    kube wait --for=condition=Established "crd/$crd" --timeout=180s
  done
  for deployment in cert-manager cert-manager-cainjector cert-manager-webhook; do
    kube -n cert-manager rollout status "deployment/$deployment" --timeout=300s
  done
  echo "cert-manager $CERT_MANAGER_VERSION est prêt (controller, cainjector, webhook et CRD)."
}

create_ca_secret() {
  [[ -s "$CA_KEY" && -s "$CA_CERT" ]] || { echo "La CA locale n'existe pas ; lance d'abord l'action prepare." >&2; exit 1; }
  kube -n "$NAMESPACE" create secret tls pme-local-root-ca     --cert="$CA_CERT"     --key="$CA_KEY"     --dry-run=client -o yaml | kube apply -f -
  echo "Secret de CA créé/mis à jour dans le namespace $NAMESPACE."
}

wait_for_local_certificate() {
  [[ -s "$CA_CERT" ]] || { echo "Certificat racine local introuvable." >&2; exit 1; }
  kube -n "$NAMESPACE" wait --for=condition=Ready issuer/pme-local-ca --timeout=180s
  kube -n "$NAMESPACE" wait --for=condition=Ready certificate/pme-local-tls --timeout=360s

  local leaf
  leaf="$(mktemp "${TMPDIR:-/tmp}/pme-local-leaf.XXXXXX")"
  trap 'rm -f "$leaf"' RETURN
  kube -n "$NAMESPACE" get secret pme-local-tls -o jsonpath='{.data.tls\.crt}' |
    python3 -c 'import base64,sys; sys.stdout.buffer.write(base64.b64decode(sys.stdin.read()))' > "$leaf"
  openssl verify -CAfile "$CA_CERT" "$leaf"
  openssl x509 -in "$leaf" -noout -checkhost localhost
  openssl x509 -in "$leaf" -noout -checkip 127.0.0.1
  openssl x509 -in "$leaf" -noout -checkip ::1
  openssl x509 -in "$leaf" -noout -checkend 3600 >/dev/null
  echo "Certificat Traefik prêt : SAN localhost, 127.0.0.1 et ::1 ; chaîne signée par la CA PME locale."
  rm -f "$leaf"
  trap - RETURN
}

case "$ACTION" in
  prepare)
    ensure_local_ca
    install_cert_manager
    ;;
  secret)
    create_ca_secret
    ;;
  wait)
    wait_for_local_certificate
    ;;
  *)
    echo "Action inconnue : $ACTION" >&2
    exit 2
    ;;
esac
