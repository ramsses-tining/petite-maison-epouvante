#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
source "$ROOT_DIR/scripts/k8s-host-platform.sh"

assert_platform() {
  local system="$1" machine="$2" expected="$3" actual
  actual="$(detect_k8s_host_platform "$system" "$machine")"
  [[ "$actual" == "$expected" ]] || {
    echo "Plateforme inattendue pour $system/$machine : '$actual' (attendu '$expected')." >&2
    exit 1
  }
}

assert_rejected() {
  local system="$1" machine="$2"
  if detect_k8s_host_platform "$system" "$machine" >/dev/null 2>&1; then
    echo "Plateforme non prise en charge acceptée à tort : $system/$machine." >&2
    exit 1
  fi
}

assert_platform Linux x86_64 "linux amd64"
assert_platform Linux aarch64 "linux arm64"
assert_platform Linux arm64 "linux arm64"
assert_platform Darwin x86_64 "darwin amd64"
assert_platform Darwin arm64 "darwin arm64"
assert_rejected MINGW64_NT-10.0 x86_64
assert_rejected FreeBSD amd64
assert_rejected Darwin ppc64

tmp="$(mktemp "${TMPDIR:-/tmp}/pme-platform-check.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
printf 'pme-platform-check\n' > "$tmp"
if command -v sha256sum >/dev/null 2>&1; then
  expected="$(sha256sum "$tmp" | awk '{print $1}')"
else
  expected="$(shasum -a 256 "$tmp" | awk '{print $1}')"
fi
verify_sha256_file "$expected" "$tmp"
if verify_sha256_file "0000000000000000000000000000000000000000000000000000000000000000" "$tmp" >/dev/null 2>&1; then
  echo "Le validateur SHA-256 a accepté un checksum incorrect." >&2
  exit 1
fi

echo "Détection OS/architecture et vérification SHA-256 : tests réussis."
