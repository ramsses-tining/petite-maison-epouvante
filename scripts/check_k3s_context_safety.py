#!/usr/bin/env python3
"""Garantit que les scripts d'exploitation K3s HA ciblent un contexte explicite."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = (
    "scripts/install_k3s_kafka_operator.sh",
    "scripts/install_k3s_data_operators.sh",
    "scripts/preflight_k3s_kafka_ha.sh",
    "scripts/apply_k3s_kafka_ha.sh",
    "scripts/preflight_k3s_postgres_ha.sh",
    "scripts/apply_k3s_postgres_ha.sh",
)
CONTEXT_GUARD = ': "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT'
KUBE_WRAPPER = 'command kubectl --context "$PME_KUBE_CONTEXT" "$@"'
PYTHON_KUBE = '["kubectl", "--context", context, *args]'
PYTHON_HEREDOC = 'python3 - "$PME_KUBE_CONTEXT" <<\'PY\''


def main() -> int:
    errors: list[str] = []
    for relative in SCRIPTS:
        path = ROOT / relative
        if not path.is_file():
            errors.append(f"{relative}: fichier absent")
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        source = "\n".join(lines)
        is_preflight = relative.endswith(
            ("preflight_k3s_kafka_ha.sh", "preflight_k3s_postgres_ha.sh")
        )
        if CONTEXT_GUARD not in source:
            errors.append(f"{relative}: PME_KUBE_CONTEXT n'est pas obligatoire")
        if KUBE_WRAPPER not in source:
            errors.append(f"{relative}: wrapper kubectl lié au contexte absent")
        if is_preflight and (PYTHON_KUBE not in source or PYTHON_HEREDOC not in source):
            errors.append(
                f"{relative}: les appels Python kubectl doivent passer --context explicitement"
            )

        in_python_context_block = False
        for number, line in enumerate(lines, start=1):
            stripped = line.strip()
            if stripped == PYTHON_HEREDOC:
                in_python_context_block = True
                continue
            if in_python_context_block:
                if stripped == "PY":
                    in_python_context_block = False
                continue
            if not stripped or stripped.startswith("#"):
                continue
            if "kubectl" not in stripped:
                continue
            if stripped.startswith("for command in") or stripped.startswith("command -v kubectl"):
                continue
            if KUBE_WRAPPER in stripped:
                continue
            if stripped.startswith(("echo ", "printf ")):
                continue
            errors.append(
                f"{relative}:{number}: référence kubectl hors wrapper/context explicite"
            )
        if in_python_context_block:
            errors.append(f"{relative}: heredoc Python de préflight non terminé")

    if errors:
        print("Échec du contrôle de contexte Kubernetes :", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(
        "Contexte K3s explicite validé : installateurs, préflights et apply Kafka/CNPG "
        "ne dépendent pas du contexte kubectl actif."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
