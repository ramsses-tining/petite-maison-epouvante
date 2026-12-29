#!/usr/bin/env python3
"""Mettre à jour uniquement les images de monitoring avec des digests OCI vérifiés."""

from __future__ import annotations

import argparse
import re
from pathlib import Path


DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}")
OWNER_RE = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,37}[a-z0-9])?")


def validate_digest(value: str) -> str:
    """Refuser toute référence qui ne contient pas un digest OCI SHA-256 complet."""
    digest = value.strip()
    if not DIGEST_RE.fullmatch(digest):
        raise ValueError(f"Digest OCI SHA-256 invalide : {value!r}")
    return digest


def update_container_image(
    manifest_path: Path,
    container_name: str,
    image_reference: str,
) -> bool:
    """Modifier l'image du conteneur demandé, sans reformater le manifeste YAML."""
    lines = manifest_path.read_text(encoding="utf-8").splitlines()
    marker = f"- name: {container_name}"
    starts = [index for index, line in enumerate(lines) if line.strip() == marker]
    if len(starts) != 1:
        raise ValueError(
            f"{manifest_path}: {marker!r} doit apparaître une fois, "
            f"{len(starts)} occurrence(s) trouvée(s)"
        )

    start = starts[0]
    container_indent = len(lines[start]) - len(lines[start].lstrip())
    image_lines: list[int] = []

    for index in range(start + 1, len(lines)):
        line = lines[index]
        stripped = line.strip()
        current_indent = len(line) - len(line.lstrip())

        # Un nouvel élément de la liste des conteneurs termine le bloc courant.
        if stripped.startswith("- ") and current_indent <= container_indent:
            break

        if re.match(r"^\s*image\s*:", line):
            image_lines.append(index)

    if len(image_lines) != 1:
        raise ValueError(
            f"{manifest_path}: le conteneur {container_name!r} doit posséder "
            f"une seule propriété image, {len(image_lines)} trouvée(s)"
        )

    image_index = image_lines[0]
    old_line = lines[image_index]
    prefix = old_line[: len(old_line) - len(old_line.lstrip())]
    new_line = f"{prefix}image: {image_reference}"
    if old_line == new_line:
        return False

    lines[image_index] = new_line
    manifest_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return True


def image_reference(owner: str, component: str, digest: str) -> str:
    """Construire une référence GHCR immuable tag + digest."""
    if not OWNER_RE.fullmatch(owner.lower()):
        raise ValueError(f"Propriétaire GHCR invalide : {owner!r}")
    validated_digest = validate_digest(digest)
    return (
        f"ghcr.io/{owner.lower()}/"
        f"petite-maison-epouvante-{component}:develop@{validated_digest}"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True, help="Propriétaire GHCR du dépôt.")
    parser.add_argument("--prometheus-digest", required=True)
    parser.add_argument("--postgres-exporter-digest", required=True)
    parser.add_argument("--root", type=Path, default=Path("."))
    args = parser.parse_args()

    targets = (
        (
            args.root / "deploy/k8s/base/monitoring.yaml",
            "prometheus",
            image_reference(args.owner, "prometheus", args.prometheus_digest),
        ),
        (
            args.root / "deploy/k8s/base/postgres-exporter.yaml",
            "postgres-exporter",
            image_reference(args.owner, "postgres-exporter", args.postgres_exporter_digest),
        ),
    )

    changed = False
    for manifest, container, reference in targets:
        changed |= update_container_image(manifest, container, reference)
        print(f"{manifest}: {container} -> {reference}")

    if not changed:
        print("Les images de monitoring Kubernetes sont déjà épinglées sur ces digests.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
