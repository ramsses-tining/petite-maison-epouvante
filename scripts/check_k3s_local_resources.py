#!/usr/bin/env python3
"""Enforce a conservative resource budget for the local single-node K3s profile."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml

LONG_RUNNING = {
    ("Deployment", "api"),
    ("Deployment", "frontend"),
    ("Deployment", "outbox-relay"),
    ("Deployment", "order-audit-consumer"),
    ("Deployment", "postgres-exporter"),
    ("Deployment", "prometheus"),
    ("Deployment", "grafana"),
    ("StatefulSet", "postgres"),
    ("StatefulSet", "keycloak"),
    ("StatefulSet", "kafka"),
}
ONE_SHOT_JOBS = {
    ("Job", "pme-db-migrate"),
    ("Job", "pme-keycloak-client-config"),
    ("Job", "pme-keycloak-demo-users"),
    ("Job", "pme-kafka-init"),
    ("Job", "pme-postgres-exporter-init"),
}


def cpu_milli(value: str | int | float) -> int:
    text = str(value)
    if text.endswith("m"):
        return int(text[:-1])
    return int(float(text) * 1000)


def memory_mi(value: str | int | float) -> int:
    text = str(value)
    for suffix, factor in (("Gi", 1024), ("Mi", 1), ("Ki", 1 / 1024)):
        if text.endswith(suffix):
            return int(float(text[: -len(suffix)]) * factor)
    # Kubernetes plain memory quantities are bytes.
    return int(int(text) / (1024 * 1024))


def container_budget(containers: list[dict[str, Any]], label: str) -> tuple[dict, dict]:
    request = {"cpu": 0, "memory": 0}
    limit = {"cpu": 0, "memory": 0}
    if not containers:
        raise SystemExit(f"{label}: aucun conteneur défini.")

    for container in containers:
        name = container.get("name", "<sans nom>")
        resources = container.get("resources", {})
        requests = resources.get("requests", {})
        limits = resources.get("limits", {})
        for key in ("cpu", "memory"):
            if key not in requests or key not in limits:
                raise SystemExit(
                    f"{label}/{name}: request et limit {key} doivent être définis."
                )
        request["cpu"] += cpu_milli(requests["cpu"])
        request["memory"] += memory_mi(requests["memory"])
        limit["cpu"] += cpu_milli(limits["cpu"])
        limit["memory"] += memory_mi(limits["memory"])
    return request, limit


def pod_budget(pod_spec: dict[str, Any], label: str) -> tuple[dict, dict]:
    regular_request, regular_limit = container_budget(
        pod_spec.get("containers", []), label
    )
    init_request = {"cpu": 0, "memory": 0}
    init_limit = {"cpu": 0, "memory": 0}
    for container in pod_spec.get("initContainers", []):
        request, limit = container_budget([container], label + "/init")
        for key in ("cpu", "memory"):
            init_request[key] = max(init_request[key], request[key])
            init_limit[key] = max(init_limit[key], limit[key])
    # Kubernetes accounts for the greater of summed app containers and the
    # largest init container, rather than adding all init containers together.
    return (
        {key: max(regular_request[key], init_request[key]) for key in ("cpu", "memory")},
        {key: max(regular_limit[key], init_limit[key]) for key in ("cpu", "memory")},
    )


def main(path: str) -> None:
    documents = [
        item
        for item in yaml.safe_load_all(Path(path).read_text(encoding="utf-8"))
        if isinstance(item, dict)
    ]
    seen: set[tuple[str, str]] = set()
    totals = {
        group: {"cpu_request": 0, "memory_request": 0, "cpu_limit": 0, "memory_limit": 0}
        for group in ("long-running", "jobs")
    }

    for item in documents:
        kind = item.get("kind")
        name = item.get("metadata", {}).get("name", "")
        identity = (kind, name)
        if identity not in LONG_RUNNING | ONE_SHOT_JOBS:
            continue
        seen.add(identity)
        pod_spec = item.get("spec", {}).get("template", {}).get("spec", {})
        request, limit = pod_budget(pod_spec, f"{kind}/{name}")
        replicas = 1
        if kind in {"Deployment", "StatefulSet"}:
            replicas = int(item.get("spec", {}).get("replicas", 1))
        elif kind == "Job":
            replicas = int(item.get("spec", {}).get("parallelism", 1))
        group = "jobs" if identity in ONE_SHOT_JOBS else "long-running"
        totals[group]["cpu_request"] += request["cpu"] * replicas
        totals[group]["memory_request"] += request["memory"] * replicas
        totals[group]["cpu_limit"] += limit["cpu"] * replicas
        totals[group]["memory_limit"] += limit["memory"] * replicas

    missing = (LONG_RUNNING | ONE_SHOT_JOBS) - seen
    if missing:
        formatted = ", ".join(f"{kind}/{name}" for kind, name in sorted(missing))
        raise SystemExit(f"Composants du profil local absents : {formatted}")

    long_running = totals["long-running"]
    jobs = totals["jobs"]
    budgets = (
        ("long-running CPU requests", long_running["cpu_request"], 500),
        ("long-running memory requests", long_running["memory_request"], 1280),
        ("one-shot Job CPU requests", jobs["cpu_request"], 75),
        ("one-shot Job memory requests", jobs["memory_request"], 200),
        ("all workload CPU limits", long_running["cpu_limit"] + jobs["cpu_limit"], 3500),
        ("all workload memory limits", long_running["memory_limit"] + jobs["memory_limit"], 3400),
    )
    for label, actual, maximum in budgets:
        if actual > maximum:
            raise SystemExit(f"Budget local dépassé : {label}={actual}, maximum={maximum}.")

    print(
        "Budget local validé : "
        f"workloads permanents {long_running['cpu_request']}m CPU / "
        f"{long_running['memory_request']}Mi requests ; "
        f"Jobs {jobs['cpu_request']}m CPU / {jobs['memory_request']}Mi requests ; "
        f"limites cumulées {long_running['cpu_limit'] + jobs['cpu_limit']}m CPU / "
        f"{long_running['memory_limit'] + jobs['memory_limit']}Mi."
    )


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: check_k3s_local_resources.py <rendered-local.yaml>")
    main(sys.argv[1])
