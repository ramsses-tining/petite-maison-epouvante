#!/usr/bin/env python3
"""Vérifie les images Docker et le verrouillage des Dev Container Features."""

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
    Path("frontend/Dockerfile.k8s"),
    Path("infra/observability/grafana/Dockerfile"),
    Path("infra/kafka/Dockerfile"),
    Path("infra/prometheus/Dockerfile"),
    Path("infra/postgres-exporter/Dockerfile"),
)

COMPOSE_FILE = Path("compose.yaml")
KUSTOMIZE_MANIFEST_DIRS = (Path("deploy/k8s"), Path("deploy/k3s"))
DEVCONTAINER_FILE = Path(".devcontainer/devcontainer.json")
DEVCONTAINER_LOCK_FILE = Path(".devcontainer/devcontainer-lock.json")

FROM_RE = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?(\S+)", re.IGNORECASE)
FROM_ALIAS_RE = re.compile(r"^\s*FROM\s+(?:--platform=\S+\s+)?\S+\s+AS\s+(\S+)", re.IGNORECASE)
COPY_FROM_RE = re.compile(r"\bCOPY\b.*?--from=([^\s]+)", re.IGNORECASE)
IMAGE_RE = re.compile(r"^\s*image:\s*['\"]?([^\s'\"]+)", re.IGNORECASE)
FEATURE_VERSION_RE = re.compile(r"^(?P<name>.+):(?P<version>\d+\.\d+\.\d+)$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?$")
LOCAL_IMAGES = {
    "petite-maison-epouvante-api:0.1.0",
    "petite-maison-epouvante-keycloak:26.8.2-pme.2",
    "petite-maison-epouvante-postgres:18.7.0-pme.1",
    "petite-maison-epouvante-frontend:0.1.0",
    "petite-maison-epouvante-grafana:13.4.1-pme.1",
    "petite-maison-epouvante-prometheus:3.17.0-pme.1",
    "petite-maison-epouvante-postgres-exporter:0.21.1-pme.1",
    "petite-maison-epouvante-kafka:4.4.0-pme.1",
}


def require_digest(reference: str, source: str) -> None:
    if "@sha256:" not in reference:
        raise ValueError(f"{source}: image externe non épinglée par digest : {reference}")
    if reference.endswith(":latest") or ":latest@" in reference:
        raise ValueError(f"{source}: tag latest interdit : {reference}")
    digest = reference.split("@sha256:", 1)[1]
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError(f"{source}: digest SHA-256 invalide : {reference}")



def validate_copy_stage_references(dockerfile: Path) -> int:
    """Vérifier que COPY --from référence uniquement des stages antérieurs."""
    aliases: dict[str, int] = {}
    current_stage = -1
    checked = 0

    for line_number, line in enumerate(
        dockerfile.read_text(encoding="utf-8").splitlines(), start=1
    ):
        from_match = FROM_RE.match(line)
        if from_match:
            current_stage += 1
            alias_match = FROM_ALIAS_RE.match(line)
            if alias_match:
                aliases[alias_match.group(1).lower()] = current_stage
            continue

        copy_match = COPY_FROM_RE.search(line)
        if not copy_match:
            continue

        source = copy_match.group(1).lower()
        if source not in aliases:
            # COPY peut également référencer une image externe ou un named context.
            continue
        if current_stage < 0 or aliases[source] >= current_stage:
            raise ValueError(
                f"{dockerfile}:{line_number}: COPY --from={source} "
                "must reference an earlier build stage"
            )
        checked += 1

    return checked

def validate_devcontainer_feature_lock(
    devcontainer: dict[str, object],
    lockfile: dict[str, object],
) -> int:
    """Vérifier la version, le digest OCI et les options du Dev Container Feature."""
    errors: list[str] = []
    features = devcontainer.get("features")
    locked = lockfile.get("features")

    if not isinstance(features, dict) or not features:
        raise ValueError(f"{DEVCONTAINER_FILE}: aucune feature déclarée")
    if not isinstance(locked, dict) or not locked:
        raise ValueError(f"{DEVCONTAINER_LOCK_FILE}: aucun verrou de feature")

    if set(features) != set(locked):
        errors.append(
            f"{DEVCONTAINER_LOCK_FILE}: les références ne correspondent pas à "
            f"{DEVCONTAINER_FILE} (devcontainer={sorted(features)}, lock={sorted(locked)})"
        )

    checked = 0
    for reference, options in features.items():
        match = FEATURE_VERSION_RE.fullmatch(reference)
        if not match:
            errors.append(
                f"{DEVCONTAINER_FILE}: la feature doit avoir une version sémantique "
                f"explicite, sans digest dans son identifiant : {reference}"
            )
            continue

        version = match.group("version")
        if not isinstance(options, dict):
            errors.append(f"{DEVCONTAINER_FILE}: options invalides pour {reference}")
            continue

        # Validation du schéma officiel de Docker-in-Docker 4.1.3.
        if match.group("name") == "ghcr.io/devcontainers/features/docker-in-docker":
            compose_mode = options.get("dockerDashComposeVersion", "latest")
            if compose_mode not in {"none", "latest", "v1", "v2"}:
                errors.append(
                    f"{DEVCONTAINER_FILE}: dockerDashComposeVersion={compose_mode!r} "
                    "n'est pas accepté (none, latest, v1 ou v2)."
                )
            for option in ("version", "mobyBuildxVersion"):
                value = options.get(option)
                if value is not None and (
                    not isinstance(value, str) or not SEMVER_RE.fullmatch(value)
                ):
                    errors.append(
                        f"{DEVCONTAINER_FILE}: l'option {option} doit être une version "
                        f"fixe, et non une valeur flottante : {value!r}"
                    )

        metadata = locked.get(reference)
        if not isinstance(metadata, dict):
            errors.append(f"{DEVCONTAINER_LOCK_FILE}: verrou absent pour {reference}")
            continue

        if metadata.get("version") != version:
            errors.append(
                f"{DEVCONTAINER_LOCK_FILE}: version différente pour {reference} "
                f"(attendue {version!r}, reçue {metadata.get('version')!r})"
            )

        resolved = metadata.get("resolved")
        integrity = metadata.get("integrity")
        expected_prefix = f"{match.group('name')}@sha256:"
        if not isinstance(resolved, str) or not resolved.startswith(expected_prefix):
            errors.append(
                f"{DEVCONTAINER_LOCK_FILE}: resolved doit contenir le digest OCI "
                f"de {match.group('name')}"
            )
            continue

        digest = resolved.removeprefix(expected_prefix)
        if not re.fullmatch(r"[0-9a-f]{64}", digest):
            errors.append(
                f"{DEVCONTAINER_LOCK_FILE}: digest OCI invalide pour {reference}"
            )
            continue
        if integrity != f"sha256:{digest}":
            errors.append(
                f"{DEVCONTAINER_LOCK_FILE}: integrity ne correspond pas au digest OCI "
                f"pour {reference}"
            )
            continue
        checked += 1

    if errors:
        raise ValueError("\n".join(errors))
    return checked


def main() -> int:
    errors: list[str] = []
    checked = 0

    for dockerfile in DOCKERFILES:
        if not dockerfile.is_file():
            errors.append(f"{dockerfile}: fichier introuvable")
            continue
        try:
            checked += validate_copy_stage_references(dockerfile)
        except ValueError as exc:
            errors.append(str(exc))
        stage_aliases: set[str] = set()
        for line_number, line in enumerate(
            dockerfile.read_text(encoding="utf-8").splitlines(), start=1
        ):
            match = FROM_RE.match(line)
            if not match:
                continue
            reference = match.group(1)
            alias_match = FROM_ALIAS_RE.match(line)
            alias = alias_match.group(1).lower() if alias_match else None

            # Un FROM qui référence un stage déjà défini est interne au Dockerfile :
            # il ne télécharge pas une image externe et n'a pas de digest propre.
            if reference.lower() in stage_aliases:
                checked += 1
                if alias:
                    stage_aliases.add(alias)
                continue

            # "scratch" est une image virtuelle réservée par Docker, sans registre
            # ni couches distantes à épingler. Toutes les vraies images restent
            # soumises à l'exigence tag + digest SHA-256 ci-dessous.
            if reference.lower() == "scratch":
                checked += 1
            elif reference.startswith("$"):
                errors.append(
                    f"{dockerfile}:{line_number}: FROM utilise une variable : {reference}"
                )
            else:
                try:
                    require_digest(reference, f"{dockerfile}:{line_number}")
                    checked += 1
                except ValueError as exc:
                    errors.append(str(exc))

            if alias:
                stage_aliases.add(alias)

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

    for manifest_dir in KUSTOMIZE_MANIFEST_DIRS:
        if not manifest_dir.is_dir():
            continue
        for manifest in sorted(manifest_dir.rglob("*.yaml")):
            if manifest.name == "kustomization.yaml":
                continue
            for line_number, line in enumerate(
                manifest.read_text(encoding="utf-8").splitlines(), start=1
            ):
                match = IMAGE_RE.match(line)
                if not match:
                    continue
                reference = match.group(1)
                try:
                    require_digest(reference, f"{manifest}:{line_number}")
                    checked += 1
                except ValueError as exc:
                    errors.append(str(exc))

    if not DEVCONTAINER_FILE.is_file():
        errors.append(f"{DEVCONTAINER_FILE}: fichier introuvable")
    elif not DEVCONTAINER_LOCK_FILE.is_file():
        errors.append(f"{DEVCONTAINER_LOCK_FILE}: lockfile introuvable")
    else:
        try:
            devcontainer = json.loads(DEVCONTAINER_FILE.read_text(encoding="utf-8"))
            lockfile = json.loads(
                DEVCONTAINER_LOCK_FILE.read_text(encoding="utf-8")
            )
            checked += validate_devcontainer_feature_lock(devcontainer, lockfile)
        except (json.JSONDecodeError, OSError, ValueError) as exc:
            errors.append(f"Configuration Dev Container invalide : {exc}")

    if errors:
        print("Échec du contrôle des références d'images :")
        for error in errors:
            print(f"- {error}")
        return 1

    print(
        f"Contrôle des images réussi : {checked} images et features "
        "versionnées et verrouillées par SHA-256."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
