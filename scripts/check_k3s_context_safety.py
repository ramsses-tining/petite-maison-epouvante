#!/usr/bin/env python3
"""Garantit que les scripts d'exploitation K3s HA ciblent un contexte explicite."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SHELL_SCRIPTS = (
    "scripts/install_k3s_kafka_operator.sh",
    "scripts/install_k3s_data_operators.sh",
    "scripts/preflight_k3s_ha.sh",
    "scripts/preflight_k3s_kafka_ha.sh",
    "scripts/preflight_k3s_postgres_ha.sh",
    "scripts/apply_k3s_kafka_ha.sh",
    "scripts/apply_k3s_postgres_ha.sh",
    "scripts/apply_k3s_app_runtime.sh",
    "scripts/preflight_k3s_storage.sh",
    "scripts/verify_k3s_storage_runtime.sh",
)
CONTEXT_GUARD = ': "${PME_KUBE_CONTEXT:?Définis PME_KUBE_CONTEXT'
KUBE_WRAPPER = 'command kubectl --context "$PME_KUBE_CONTEXT" "$@"'
PYTHON_KUBECTL = '["kubectl", "--context", context, *command]'
PYTHON_CONTEXT_ARGUMENT = 'parser.add_argument("--context", required=True'
COMMON_PREFLIGHT = "bash scripts/preflight_k3s_ha.sh"
STORAGE_PREFLIGHT = "bash scripts/preflight_k3s_storage.sh"


def main() -> int:
    errors: list[str] = []
    for relative in SHELL_SCRIPTS:
        path = ROOT / relative
        if not path.is_file():
            errors.append(f"{relative}: fichier absent")
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        source = "\n".join(lines)
        if CONTEXT_GUARD not in source:
            errors.append(f"{relative}: PME_KUBE_CONTEXT n'est pas obligatoire")
        if KUBE_WRAPPER not in source:
            errors.append(f"{relative}: wrapper kubectl lié au contexte absent")
        if relative in {
            "scripts/install_k3s_kafka_operator.sh",
            "scripts/install_k3s_data_operators.sh",
            "scripts/preflight_k3s_kafka_ha.sh",
            "scripts/preflight_k3s_postgres_ha.sh",
            "scripts/apply_k3s_app_runtime.sh",
        } and STORAGE_PREFLIGHT not in source:
            errors.append(f"{relative}: préflight stockage CSI commun absent")

        if relative == "scripts/preflight_k3s_storage.sh" and COMMON_PREFLIGHT not in source:
            errors.append(f"{relative}: préflight HA de base absent")
        if relative == "scripts/preflight_k3s_storage.sh" and "scripts/check_k3s_csi_runtime.py" not in source:
            errors.append(f"{relative}: vérificateur CSI absent")

        for number, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if "kubectl" not in stripped:
                continue
            if stripped.startswith("for command in") or stripped.startswith("command -v kubectl"):
                continue
            if KUBE_WRAPPER in stripped or stripped.startswith(("echo ", "printf ")):
                continue
            errors.append(
                f"{relative}:{number}: référence kubectl hors wrapper/context explicite"
            )

    helper = ROOT / "scripts/check_k3s_ha_prerequisites.py"
    if not helper.is_file():
        errors.append("scripts/check_k3s_ha_prerequisites.py: fichier absent")
    else:
        source = helper.read_text(encoding="utf-8")
        if PYTHON_KUBECTL not in source:
            errors.append("check_k3s_ha_prerequisites.py: kubectl doit être appelé avec --context")
        if PYTHON_CONTEXT_ARGUMENT not in source:
            errors.append("check_k3s_ha_prerequisites.py: argument --context obligatoire absent")

    csi_helper = ROOT / "scripts/check_k3s_csi_runtime.py"
    if not csi_helper.is_file():
        errors.append("scripts/check_k3s_csi_runtime.py: fichier absent")
    else:
        source = csi_helper.read_text(encoding="utf-8")
        if PYTHON_KUBECTL not in source:
            errors.append("check_k3s_csi_runtime.py: kubectl doit être appelé avec --context")
        if PYTHON_CONTEXT_ARGUMENT not in source:
            errors.append("check_k3s_csi_runtime.py: argument --context obligatoire absent")

    if errors:
        print("Échec du contrôle de contexte/topologie K3s :", file=sys.stderr)
        for error in errors:
            print(f"- {error}", file=sys.stderr)
        return 1
    print(
        "Contexte explicite et préflight HA validés : installateurs, préflights et apply "
        "vérifient le même contexte ; aucune dépendance au contexte kubectl courant."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
