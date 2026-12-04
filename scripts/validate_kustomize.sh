#!/usr/bin/env bash
# Télécharge Kustomize à une version fixe et vérifie le checksum officiel.
set -Eeuo pipefail

VERSION="5.8.3"
ARCHIVE="kustomize_v${VERSION}_linux_amd64.tar.gz"
EXPECTED_SHA256="cb9e31198d3f63b44848bd0afc4c8efc56e6cfef9c93a4a39a211940e6decd61"
ASSET_ID="621661332"
API_URL="https://api.github.com/repos/kubernetes-sigs/kustomize/releases/assets/${ASSET_ID}"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT

CURL_HEADERS=(-H "Accept: application/octet-stream" -H "X-GitHub-Api-Version: 2022-11-28")
if [[ -n "${GITHUB_TOKEN:-}" ]]; then
  CURL_HEADERS+=(-H "Authorization: Bearer ${GITHUB_TOKEN}")
fi
curl --fail --location --retry 3 --retry-delay 2 "${CURL_HEADERS[@]}" "$API_URL" --output "$TEMP_DIR/$ARCHIVE"
printf '%s  %s\n' "$EXPECTED_SHA256" "$TEMP_DIR/$ARCHIVE" | sha256sum --check
tar -xzf "$TEMP_DIR/$ARCHIVE" -C "$TEMP_DIR"

test -x "$TEMP_DIR/kustomize"
"$TEMP_DIR/kustomize" version

"$TEMP_DIR/kustomize" build deploy/k8s/overlays/demo > "$TEMP_DIR/rendered.yaml"

for expected_kind in Namespace ConfigMap StatefulSet Deployment Job Service; do
  if ! grep -Fq "kind: $expected_kind" "$TEMP_DIR/rendered.yaml"; then
    echo "Ressource Kubernetes attendue absente du rendu : $expected_kind" >&2
    exit 1
  fi
done

python3 scripts/check_image_pins.py
python3 scripts/check_k8s_storage.py
bash -n scripts/bootstrap-k8s-demo.sh

echo "Kustomize $VERSION : rendu demo valide, ressources attendues présentes et images épinglées."
