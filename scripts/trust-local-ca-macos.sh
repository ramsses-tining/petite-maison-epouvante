#!/usr/bin/env bash
# Ajoute explicitement la CA locale PME au trousseau système macOS.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CA_CERT="$ROOT_DIR/.local/pki/pme-local-root-ca.crt"
SYSTEM_KEYCHAIN="/Library/Keychains/System.keychain"
CA_COMMON_NAME="PME Local Development Root CA"

[[ "$(uname -s)" == "Darwin" ]] || {
  echo "Ce script est réservé à macOS. Sur Linux, installe le certificat dans le magasin système de CA." >&2
  exit 1
}
command -v security >/dev/null 2>&1 || { echo "La commande macOS security est introuvable." >&2; exit 1; }
command -v openssl >/dev/null 2>&1 || { echo "openssl est requis." >&2; exit 1; }
[[ -s "$CA_CERT" ]] || {
  echo "CA locale introuvable : $CA_CERT"
  echo "Lance d'abord bash scripts/k8s-demo.sh pour générer la CA."
  exit 1
}

EXPECTED_FINGERPRINT="$(openssl x509 -in "$CA_CERT" -noout -fingerprint -sha256)"
EXISTING_FINGERPRINT="$(
  security find-certificate -a -c "$CA_COMMON_NAME" -p "$SYSTEM_KEYCHAIN" 2>/dev/null |
    openssl x509 -noout -fingerprint -sha256 2>/dev/null || true
)"

if [[ "$EXISTING_FINGERPRINT" != "$EXPECTED_FINGERPRINT" ]]; then
  echo "Ajout de la CA PME au trousseau système macOS. macOS va demander une autorisation administrateur."
  sudo security add-trusted-cert -d -r trustRoot -k "$SYSTEM_KEYCHAIN" "$CA_CERT"
else
  echo "La CA PME correspondante est déjà présente dans le trousseau système."
fi

security find-certificate -a -c "$CA_COMMON_NAME" "$SYSTEM_KEYCHAIN" >/dev/null
echo "CA locale PME présente dans le trousseau système macOS."
echo "Redémarre Chrome/Safari pour qu'ils reprennent la confiance du trousseau."
echo "Firefox peut nécessiter l'import séparé de la CA dans ses autorités."
