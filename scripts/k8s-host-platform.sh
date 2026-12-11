#!/usr/bin/env bash
# Détection portable de l'OS et de l'architecture hôte pour les outils K3d.
# K3d exécute les nœuds K3s dans des conteneurs Linux ; seuls les binaires
# clients (k3d/kubectl) doivent correspondre à l'OS du poste.
set -Eeuo pipefail

detect_k8s_host_platform() {
  local system="${1:-$(uname -s)}"
  local machine="${2:-$(uname -m)}"
  local os arch

  case "$system" in
    Linux) os="linux" ;;
    Darwin) os="darwin" ;;
    MINGW*|MSYS*|CYGWIN*)
      echo "Windows natif/Git Bash n'est pas pris en charge. Lance ce script dans Ubuntu sous WSL2." >&2
      return 1
      ;;
    *)
      echo "Système hôte non pris en charge : $system. Utilise macOS ou Linux/WSL2." >&2
      return 1
      ;;
  esac

  case "$machine" in
    x86_64|amd64) arch="amd64" ;;
    arm64|aarch64) arch="arm64" ;;
    *)
      echo "Architecture hôte non prise en charge : $machine." >&2
      return 1
      ;;
  esac

  printf '%s %s\n' "$os" "$arch"
}

verify_sha256_file() {
  local expected="$1"
  local file="$2"
  local actual

  [[ "$expected" =~ ^[0-9a-f]{64}$ ]] || {
    echo "La valeur SHA-256 attendue n'est pas valide." >&2
    return 1
  }
  [[ -f "$file" ]] || {
    echo "Fichier à vérifier introuvable : $file" >&2
    return 1
  }

  # macOS fournit shasum nativement ; Linux fournit généralement sha256sum.
  if [[ "$(uname -s)" == "Darwin" ]] && command -v shasum >/dev/null 2>&1; then
    actual="$(shasum -a 256 "$file" | awk '{print $1}')"
  elif command -v sha256sum >/dev/null 2>&1; then
    actual="$(sha256sum "$file" | awk '{print $1}')"
  elif command -v shasum >/dev/null 2>&1; then
    actual="$(shasum -a 256 "$file" | awk '{print $1}')"
  else
    echo "Aucun outil SHA-256 disponible (sha256sum ou shasum)." >&2
    return 1
  fi

  [[ "$actual" == "$expected" ]] || {
    echo "Checksum SHA-256 invalide pour $file." >&2
    return 1
  }
}
