#!/usr/bin/env python3
"""Vérifie que les StatefulSets montent réellement leurs volumes persistants.

Kustomize et le schéma Kubernetes acceptent un volumeClaimTemplate qui n'est
jamais référencé dans volumeMounts. Ce contrôle protège cette propriété métier.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CHECKS = (
    (
        Path("deploy/k8s/base/postgres.yaml"),
        "postgres-data",
        "/var/lib/postgresql",
    ),
    (
        Path("deploy/k8s/base/keycloak.yaml"),
        "keycloak-data",
        "/opt/keycloak/data/h2",
    ),
    (
        Path("deploy/k8s/base/kafka.yaml"),
        "kafka-data",
        "/var/lib/kafka/data",
    ),
)


def require_claim_and_mount(
    manifest: Path,
    claim_name: str,
    mount_path: str,
) -> None:
    if not manifest.is_file():
        raise ValueError(f"{manifest}: manifeste introuvable")

    content = manifest.read_text(encoding="utf-8")
    template_pattern = re.compile(
        rf"(?m)^      volumeClaimTemplates:\n"
        rf"        - metadata:\n"
        rf"            name: {re.escape(claim_name)}\s*$"
    )
    mount_pattern = re.compile(
        rf"(?m)^            - name: {re.escape(claim_name)}\n"
        rf"              mountPath: {re.escape(mount_path)}\s*$"
    )

    if not template_pattern.search(content):
        raise ValueError(
            f"{manifest}: volumeClaimTemplate {claim_name!r} absent ou mal formé"
        )
    if not mount_pattern.search(content):
        raise ValueError(
            f"{manifest}: le PVC {claim_name!r} n'est pas monté sur {mount_path!r}"
        )


def require_postgres_compose_parity() -> None:
    compose = Path("compose.yaml")
    if not compose.is_file():
        raise ValueError(f"{compose}: fichier introuvable")

    content = compose.read_text(encoding="utf-8")
    expected = re.compile(r"(?m)^\s+- postgres_data:/var/lib/postgresql\s*$")
    if not expected.search(content):
        raise ValueError(
            "compose.yaml: le volume postgres_data n'est plus monté "
            "sur /var/lib/postgresql ; revalider la parité Compose/Kubernetes"
        )


def main() -> int:
    try:
        for manifest, claim_name, mount_path in CHECKS:
            require_claim_and_mount(manifest, claim_name, mount_path)
            print(f"PVC vérifié : {manifest} / {claim_name} -> {mount_path}")

        require_postgres_compose_parity()
        print("Parité PostgreSQL vérifiée : Compose et Kubernetes utilisent /var/lib/postgresql.")
    except (OSError, ValueError) as error:
        print(f"Échec du contrôle des volumes persistants : {error}", file=sys.stderr)
        return 1

    print("Contrôle des PVC réussi : tous les volumes persistants sont montés.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
