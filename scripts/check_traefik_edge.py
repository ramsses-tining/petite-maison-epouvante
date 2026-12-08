#!/usr/bin/env python3
"""Vérifier le contrat sécurité des routes Traefik PME à partir des rendus Kustomize."""

from __future__ import annotations

import argparse
from pathlib import Path
from typing import Any

import yaml


def read_documents(path: Path) -> list[dict[str, Any]]:
    documents = [item for item in yaml.safe_load_all(path.read_text(encoding="utf-8")) if item]
    if not documents:
        raise ValueError(f"Aucune ressource Kubernetes dans {path}.")
    return documents


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def middleware_map(documents: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        item.get("metadata", {}).get("name"): item
        for item in documents
        if item.get("kind") == "Middleware"
    }


def ingress_map(documents: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {
        item.get("metadata", {}).get("name"): item
        for item in documents
        if item.get("kind") == "Ingress"
    }


def paths(ingress: dict[str, Any]) -> dict[str, str]:
    result: dict[str, str] = {}
    for rule in ingress.get("spec", {}).get("rules", []):
        http = rule.get("http", {})
        for item in http.get("paths", []):
            result[item["path"]] = item["backend"]["service"]["name"]
    return result


def check_common(documents: list[dict[str, Any]], label: str) -> None:
    middlewares = middleware_map(documents)
    require(
        {"pme-security-headers", "pme-silent-sso-headers", "pme-api-strip-prefix", "pme-api-rate-limit", "pme-redirect-to-https"}
        <= set(middlewares),
        f"{label}: middleware de sécurité manquant.",
    )
    headers = middlewares["pme-security-headers"].get("spec", {}).get("headers", {})
    require(headers.get("contentTypeNosniff") is True, f"{label}: X-Content-Type-Options absent.")
    require(headers.get("frameDeny") is True, f"{label}: protection anti-framing absente.")
    require(headers.get("stsSeconds", 0) >= 15552000, f"{label}: HSTS trop court ou absent.")
    require(headers.get("forceSTSHeader") is True, f"{label}: HSTS doit être propagé derrière la terminaison TLS Codespaces.")
    silent_headers = middlewares["pme-silent-sso-headers"].get("spec", {}).get("headers", {})
    require(silent_headers.get("contentTypeNosniff") is True, f"{label}: en-tête nosniff absent du callback SSO.")
    require(silent_headers.get("customFrameOptionsValue") == "SAMEORIGIN", f"{label}: le callback SSO doit autoriser uniquement le framing same-origin.")
    require(silent_headers.get("contentSecurityPolicy") == "default-src 'none'; script-src 'unsafe-inline'; frame-ancestors 'self'; base-uri 'none'", f"{label}: CSP restrictive absente du callback SSO.")
    require(silent_headers.get("frameDeny") is not True, f"{label}: le callback SSO ne doit pas réactiver X-Frame-Options DENY.")
    require(
        middlewares["pme-api-strip-prefix"].get("spec", {}).get("stripPrefix", {}).get("prefixes") == ["/api"],
        f"{label}: le préfixe /api doit être retiré avant FastAPI.",
    )
    rate_limit = middlewares["pme-api-rate-limit"].get("spec", {}).get("rateLimit", {})
    require(rate_limit.get("average") == 120 and rate_limit.get("burst") == 60, f"{label}: limite API inattendue.")


def check_demo(path: Path) -> None:
    documents = read_documents(path)
    check_common(documents, "demo")
    ingresses = ingress_map(documents)
    require({"pme-public", "pme-public-api", "pme-silent-sso"} <= set(ingresses), "demo: les Ingress boutique, API et callback SSO attendus sont absents.")
    web = ingresses["pme-public"]
    api = ingresses["pme-public-api"]
    web_paths = paths(web)
    api_paths = paths(api)
    require(web.get("spec", {}).get("ingressClassName") == "traefik", "demo: ingressClassName doit être traefik.")
    require(web_paths.get("/realms/pme") == "keycloak", "demo: le realm pme doit pointer vers Keycloak.")
    require(web_paths.get("/resources") == "keycloak", "demo: les ressources Keycloak sont absentes.")
    require(web_paths.get("/") == "frontend", "demo: la racine doit pointer vers le frontend.")
    require(api_paths == {"/api": "api"}, "demo: l'Ingress API doit uniquement exposer /api vers FastAPI.")
    silent = ingresses["pme-silent-sso"]
    silent_paths = paths(silent)
    require(silent_paths == {"/silent-check-sso.html": "frontend"}, "demo: le callback SSO doit être isolé sur le frontend.")
    silent_rule = silent.get("spec", {}).get("rules", [])[0].get("http", {}).get("paths", [])[0]
    require(silent_rule.get("pathType") == "Exact", "demo: le callback SSO doit utiliser une route exacte.")
    silent_annotations = silent.get("metadata", {}).get("annotations", {})
    require(silent_annotations.get("traefik.ingress.kubernetes.io/router.priority") == "1000", "demo: la route exacte SSO doit primer sur la route frontend générale.")
    require("pme-demo-pme-silent-sso-headers@kubernetescrd" in silent_annotations.get("traefik.ingress.kubernetes.io/router.middlewares", ""), "demo: middleware same-origin absent du callback SSO.")
    for name, ingress in (("web", web), ("api", api)):
        annotations = ingress.get("metadata", {}).get("annotations", {})
        require(
            "pme-demo-pme-security-headers@kubernetescrd" in annotations.get("traefik.ingress.kubernetes.io/router.middlewares", ""),
            f"demo {name}: middleware d'en-têtes absent.",
        )
    api_annotations = api.get("metadata", {}).get("annotations", {})
    refs = api_annotations.get("traefik.ingress.kubernetes.io/router.middlewares", "")
    require("pme-demo-pme-api-strip-prefix@kubernetescrd" in refs, "demo: stripPrefix non attaché à l'Ingress API.")
    require("pme-demo-pme-api-rate-limit@kubernetescrd" in refs, "demo: rate limit non attaché à l'Ingress API.")
    require(
        all("/admin" not in p for p in web_paths) and all("/realms/master" not in p for p in web_paths),
        "demo: un chemin d'administration ne doit pas être publié vers Keycloak.",
    )


def check_production(path: Path) -> None:
    documents = read_documents(path)
    check_common(documents, "production")
    ingresses = ingress_map(documents)
    require({"pme-public", "pme-public-api", "pme-silent-sso", "pme-http-to-https"} <= set(ingresses), "production: Ingress HTTPS/API/callback SSO/redirection manquant.")
    for name in ("pme-public", "pme-public-api", "pme-silent-sso"):
        ingress = ingresses[name]
        annotations = ingress.get("metadata", {}).get("annotations", {})
        require(
            annotations.get("traefik.ingress.kubernetes.io/router.entrypoints") == "websecure",
            f"production {name}: la route doit utiliser websecure.",
        )
        tls = ingress.get("spec", {}).get("tls", [])
        require(
            len(tls) == 1 and tls[0].get("secretName") == "pme-edge-tls",
            f"production {name}: le secret TLS pme-edge-tls est requis.",
        )
        hosts = tls[0].get("hosts", [])
        rule_hosts = [rule.get("host") for rule in ingress.get("spec", {}).get("rules", [])]
        require(
            len(hosts) == 1 and hosts[0] and rule_hosts == hosts,
            f"production {name}: le host TLS doit correspondre exactement au host Ingress.",
        )
    production_hosts = {
        rule.get("host")
        for name in ("pme-public", "pme-public-api", "pme-silent-sso")
        for rule in ingresses[name].get("spec", {}).get("rules", [])
    }
    redirect = ingresses["pme-http-to-https"]
    redirect_hosts = {
        rule.get("host")
        for rule in redirect.get("spec", {}).get("rules", [])
    }
    require(
        len(production_hosts) == 1 and redirect_hosts == production_hosts,
        "production: les routeurs HTTP et HTTPS doivent utiliser le même domaine.",
    )
    redirect_annotations = redirect.get("metadata", {}).get("annotations", {})
    require(
        redirect_annotations.get("traefik.ingress.kubernetes.io/router.entrypoints") == "web",
        "production: la redirection doit écouter sur web.",
    )
    require(
        "pme-demo-pme-redirect-to-https@kubernetescrd"
        in redirect_annotations.get("traefik.ingress.kubernetes.io/router.middlewares", ""),
        "production: le middleware de redirection HTTPS n'est pas attaché.",
    )
    require(paths(ingresses["pme-public-api"]) == {"/api": "api"}, "production: l'API doit être seule sur le routeur /api.")
    api_refs = ingresses["pme-public-api"].get("metadata", {}).get("annotations", {}).get(
        "traefik.ingress.kubernetes.io/router.middlewares", ""
    )
    require(
        "pme-demo-pme-api-strip-prefix@kubernetescrd" in api_refs
        and "pme-demo-pme-api-rate-limit@kubernetescrd" in api_refs
        and "pme-demo-pme-security-headers@kubernetescrd" in api_refs,
        "production: les trois middlewares doivent être attachés au routeur API.",
    )
    silent = ingresses["pme-silent-sso"]
    silent_paths = paths(silent)
    require(silent_paths == {"/silent-check-sso.html": "frontend"}, "production: le callback SSO doit pointer uniquement vers le frontend.")
    silent_rule = silent.get("spec", {}).get("rules", [])[0].get("http", {}).get("paths", [])[0]
    require(silent_rule.get("pathType") == "Exact", "production: le callback SSO doit utiliser une route exacte.")
    silent_annotations = silent.get("metadata", {}).get("annotations", {})
    require(silent_annotations.get("traefik.ingress.kubernetes.io/router.priority") == "1000", "production: la route exacte SSO doit primer sur la route frontend générale.")
    require("pme-demo-pme-silent-sso-headers@kubernetescrd" in silent_annotations.get("traefik.ingress.kubernetes.io/router.middlewares", ""), "production: middleware same-origin absent du callback SSO.")
    web_paths = paths(ingresses["pme-public"])
    require(
        web_paths.get("/realms/pme") == "keycloak"
        and web_paths.get("/resources") == "keycloak"
        and web_paths.get("/") == "frontend",
        "production: routage frontend/OIDC incomplet.",
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", required=True, type=Path)
    parser.add_argument("--production", required=True, type=Path)
    args = parser.parse_args()
    check_demo(args.demo)
    check_production(args.production)
    print("Contrat Traefik vérifié : routes publiques limitées, API stripPrefix/rate-limit, en-têtes, TLS et redirection HTTPS.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
        raise SystemExit(f"Échec du contrôle Traefik : {error}") from error
