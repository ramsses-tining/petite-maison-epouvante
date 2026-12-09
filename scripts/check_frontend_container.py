#!/usr/bin/env python3
"""Vérifier que le frontend Kubernetes sert un build statique et sûr."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "deploy/k8s/base/application.yaml"
DOCKERFILE = ROOT / "frontend/Dockerfile.k8s"
SERVER = ROOT / "frontend/server.mjs"
INDEX = ROOT / "frontend/index.html"
AUTH_PROVIDER = ROOT / "frontend/src/auth/AuthProvider.jsx"
API_CLIENT = ROOT / "frontend/src/api/client.js"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def read_documents(path: Path) -> list[dict[str, Any]]:
    documents = [item for item in yaml.safe_load_all(path.read_text(encoding="utf-8")) if item]
    require(bool(documents), f"Aucune ressource Kubernetes dans {path}.")
    return documents


def check_manifest() -> None:
    deployments = {
        item.get("metadata", {}).get("name"): item
        for item in read_documents(MANIFEST)
        if item.get("kind") == "Deployment"
    }
    frontend = deployments.get("frontend")
    require(frontend is not None, "Le Deployment frontend est absent.")

    pod_spec = frontend.get("spec", {}).get("template", {}).get("spec", {})
    containers = pod_spec.get("containers", [])
    require(len(containers) == 1, "Le frontend doit avoir un seul conteneur dédié.")
    container = containers[0]

    command = container.get("command", [])
    args = container.get("args", [])
    require(
        not any("vite" in str(value).lower() for value in [*command, *args]),
        "Le Deployment Kubernetes ne doit pas démarrer le serveur de développement Vite.",
    )
    require(
        not command and not args,
        "Le Deployment doit utiliser le CMD du Dockerfile statique, sans override.",
    )

    for probe_name in ("startupProbe", "readinessProbe", "livenessProbe"):
        probe = container.get(probe_name, {})
        require(
            probe.get("httpGet", {}).get("path") == "/healthz",
            f"La sonde {probe_name} doit vérifier /healthz sur le serveur statique.",
        )

    require(
        container.get("securityContext", {}).get("readOnlyRootFilesystem") is True,
        "Le système de fichiers du frontend doit rester en lecture seule.",
    )
    require(
        pod_spec.get("securityContext", {}).get("runAsNonRoot") is True,
        "Le frontend doit fonctionner sans privilèges root.",
    )
    env_names = {item.get("name") for item in container.get("env", [])}
    require(
        {"VITE_KEYCLOAK_URL", "VITE_FRONTEND_PUBLIC_URL", "VITE_API_BASE_URL"} <= env_names,
        "Les trois paramètres runtime Keycloak/frontend/API doivent être transmis au conteneur.",
    )
    require(
        not container.get("volumeMounts"),
        "Le frontend statique ne doit pas monter de cache Vite ou de volume temporaire.",
    )


def check_image_and_runtime() -> None:
    dockerfile = DOCKERFILE.read_text(encoding="utf-8")
    server = SERVER.read_text(encoding="utf-8")
    index = INDEX.read_text(encoding="utf-8")
    auth = AUTH_PROVIDER.read_text(encoding="utf-8")
    api = API_CLIENT.read_text(encoding="utf-8")

    require("RUN npm run build" in dockerfile, "L'image K3d doit compiler le frontend avec npm run build.")
    for package_pin in (
        "libc-bin=2.41-12+deb13u6",
        "libc6=2.41-12+deb13u6",
        "libzstd1=1.5.7+dfsg-1+deb13u1",
        "libssl3t64=3.5.10-1~deb13u1",
        "openssl-provider-legacy=3.5.10-1~deb13u1",
    ):
        require(package_pin in dockerfile, f"Correctif système épinglé absent de l'image K3d : {package_pin}.")
    require('CMD ["node", "server.mjs"]' in dockerfile, "L'image K3d doit lancer le serveur statique Node.")
    require("node_modules/vite/bin/vite.js" not in dockerfile, "L'image K3d ne doit pas démarrer Vite.")
    require('if (pathname === "/healthz")' in server, "Le serveur statique doit fournir /healthz.")
    require('if (pathname === "/runtime-config.js")' in server, "Le serveur statique doit injecter la configuration runtime.")
    require('window.__PME_CONFIG__' in server, "La configuration frontend runtime est absente.")
    require("/runtime-config.js" in index, "runtime-config.js doit être chargé par index.html.")
    require(
        index.index("/runtime-config.js") < index.index('type="module"'),
        "La configuration runtime doit être chargée avant le module React.",
    )
    require("runtimeConfig.keycloakUrl" in auth and "runtimeConfig.frontendPublicUrl" in auth,
            "Keycloak et l'origine frontend doivent lire la configuration runtime.")
    require("runtimeConfig.apiBaseUrl" in api, "L'API frontend doit lire la configuration runtime.")


def main() -> int:
    check_manifest()
    check_image_and_runtime()
    print("Frontend K3d validé : build statique, configuration runtime, probes et sécurité.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        raise SystemExit(f"Échec du contrôle du frontend Kubernetes : {error}") from error
