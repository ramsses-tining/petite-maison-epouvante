#!/usr/bin/env bash
# Génère une CA et les certificats dédiés au profil local mTLS API -> PostgreSQL.
# Les clés privées restent dans .local/mtls (ignoré par Git).
set -Eeuo pipefail
umask 077

ROOT_DIR="$(cd -- "$(dirname -- "$0")/.." && pwd)"
CERT_DIR="$ROOT_DIR/.local/mtls"
CA_KEY="$CERT_DIR/ca.key"
CA_CERT="$CERT_DIR/ca.crt"

if ! command -v openssl >/dev/null 2>&1; then
  echo "OpenSSL est requis pour générer les certificats mTLS." >&2
  exit 1
fi

mkdir -p "$CERT_DIR"
chmod 700 "$CERT_DIR"

if [[ -e "$CA_KEY" || -e "$CA_CERT" ]]; then
  if [[ ! -s "$CA_KEY" || ! -s "$CA_CERT" ]]; then
    echo "La CA locale est incomplète. Ne supprime pas un seul fichier : vérifie $CERT_DIR." >&2
    exit 1
  fi
  if ! openssl x509 -in "$CA_CERT" -checkend 2592000 -noout >/dev/null; then
    echo "La CA locale expire dans moins de 30 jours. Renouvelle-la explicitement avant de continuer." >&2
    exit 1
  fi
else
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$CA_KEY"
  openssl req -x509 -new -key "$CA_KEY" -sha256 -days 3650 \
    -out "$CA_CERT" \
    -subj "/CN=PME Local Development CA" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,keyCertSign,cRLSign"
fi

chmod 600 "$CA_KEY"
chmod 644 "$CA_CERT"

issue_certificate() {
  local name="$1"
  local common_name="$2"
  local usage="$3"
  local key="$CERT_DIR/$name.key"
  local cert="$CERT_DIR/$name.crt"
  local csr="$CERT_DIR/$name.csr"
  local extension_file="$CERT_DIR/$name.ext"
  local section

  if [[ "$usage" == "server" ]]; then
    section="server_cert"
  else
    section="client_cert"
  fi

  if [[ -s "$key" && -s "$cert" ]] \
    && openssl x509 -in "$cert" -checkend 2592000 -noout >/dev/null 2>&1; then
    return
  fi

  rm -f "$key" "$cert" "$csr" "$extension_file"
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out "$key"
  openssl req -new -key "$key" -out "$csr" -subj "/CN=$common_name"

  if [[ "$usage" == "server" ]]; then
    cat > "$extension_file" <<'EOF'
[server_cert]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=serverAuth
subjectAltName=DNS:db
EOF
  else
    cat > "$extension_file" <<'EOF'
[client_cert]
basicConstraints=critical,CA:FALSE
keyUsage=critical,digitalSignature,keyEncipherment
extendedKeyUsage=clientAuth
EOF
  fi

  openssl x509 -req -in "$csr" -CA "$CA_CERT" -CAkey "$CA_KEY" \
    -CAcreateserial -out "$cert" -days 365 -sha256 \
    -extfile "$extension_file" -extensions "$section"

  rm -f "$csr" "$extension_file"
  chmod 600 "$key"
  chmod 644 "$cert"
}

# Le CN du certificat client correspond au rôle PostgreSQL utilisé par l'API.
issue_certificate "postgres-server" "db" "server"
issue_certificate "api-client" "pme_app" "client"

openssl verify -CAfile "$CA_CERT" -purpose sslserver \
  -verify_hostname db "$CERT_DIR/postgres-server.crt" >/dev/null
openssl verify -CAfile "$CA_CERT" -purpose sslclient \
  "$CERT_DIR/api-client.crt" >/dev/null

echo "Certificats mTLS locaux générés et vérifiés dans .local/mtls."
echo "La clé privée de la CA n'est montée dans aucun conteneur."
