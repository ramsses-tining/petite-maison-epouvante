#!/usr/bin/env python3
"""Vérifie que toutes les images externes sont référencées par tag et digest."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

DOCKERFILES = (
    Path(".devcontainer/Dockerfile"),
    Path("backend/Dockerfile"),
    Path("infra/postgres/Dockerfile"),
    Path("infra/keycloak/Dockerfile"),
    Path("frontend/Dockerfile"),
    Path("infra/observability/grafana/Dockerfile"),
)

COMPOSE_FILE = Path("compose.yaml")
DEVCONTAINER_FILE = Path(".devcontainer/devcontainer.json")

FROM_RE = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", re.IGNORECASE)
IMAGE_RE = re.compile(r"^\s*image:\s*['\"]?([^\s'\"]+)", re.IGNORECASE)
LOCAL_IMAGES = {
    "petite-maison-epouvante-api:0.1.0",
    "petite-maison-epouvante-keycloak:26.8.2-pme.2",
    "petite-maison-epouvante-postgres:18.7.0-pme.1",
    "petite-maison-epouvante-frontend:0.1.0",
    "petite-maison-epouvante-grafana:13.3.2-pme.1",
}


def require_digest(reference: str, source: str) -> None:
    if "@sha256:" not in reference:
        raise ValueError(f"{source}: image externe non épinglée par digest : {reference}")
    if reference.endswith(":latest") or ":latest@" in reference:
        raise ValueError(f"{source}: tag latest interdit : {reference}")
    digest = reference.split("@sha256:", 1)[1]
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError(f"{source}: digest SHA-256 invalide : {reference}")


def main() -> int:
    errors: list[str] = []
    checked = 0

    for dockerfile in DOCKERFILES:
        if not dockerfile.is_file():
            errors.append(f"{dockerfile}: fichier introuvable")
            continue
        for line_number, line in enumerate(
            dockerfile.read_text(encoding="utf-8").splitlines(), start=1
        ):
            match = FROM_RE.match(line)
            if not match:
                continue
            reference = match.group(1)
            # "scratch" est une image virtuelle réservée par Docker, sans registre
            # ni couches distantes à épingler. Toutes les vraies images restent
            # soumises à l'exigence tag + digest SHA-256 ci-dessous.
            if reference.lower() == "scratch":
                checked += 1
                continue
            if reference.startswith("$"):
                errors.append(
                    f"{dockerfile}:{line_number}: FROM utilise une variable : {reference}"
                )
                continue
            try:
                require_digest(reference, f"{dockerfile}:{line_number}")
                checked += 1
            except ValueError as exc:
                errors.append(str(exc))

    if not COMPOSE_FILE.is_file():
        errors.append(f"{COMPOSE_FILE}: fichier introuvable")
    else:
        for line_number, line in enumerate(
            COMPOSE_FILE.read_text(encoding="utf-8").splitlines(), start=1
        ):
            match = IMAGE_RE.match(line)
            if not match:
                continue
            reference = match.group(1)
            if reference in LOCAL_IMAGES:
                checked += 1
                continue
            try:
                require_digest(reference, f"{COMPOSE_FILE}:{line_number}")
                checked += 1
            except ValueError as exc:
                errors.append(str(exc))

    if not DEVCONTAINER_FILE.is_file():
        errors.append(f"{DEVCONTAINER_FILE}: fichier introuvable")
    else:
        try:
            devcontainer = json.loads(DEVCONTAINER_FILE.read_text(encoding="utf-8"))
            features = devcontainer.get("features", {})
            if not features:
                errors.append(f"{DEVCONTAINER_FILE}: aucune feature déclarée")
            for feature in features:
                try:
                    require_digest(feature, str(DEVCONTAINER_FILE))
                    checked += 1
                except ValueError as exc:
                    errors.append(str(exc))
        except (json.JSONDecodeError, OSError) as exc:
            errors.append(f"{DEVCONTAINER_FILE}: JSON illisible : {exc}")

    if errors:
        print("Échec du contrôle des références d'images :")
        for error in errors:
            print(f"- {error}")
        return 1

    print(f"Contrôle des images réussi : {checked} références versionnées et épinglées.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
