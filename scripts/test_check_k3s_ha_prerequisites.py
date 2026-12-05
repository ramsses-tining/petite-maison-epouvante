#!/usr/bin/env python3
"""Unit tests for the read-only K3s HA prerequisite checker."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from check_k3s_ha_prerequisites import (
    PreflightError,
    kubectl_output,
    validate_prerequisites,
)


def make_node(name: str, role: str, zone: str, *, ready: bool = True, schedulable: bool = True) -> dict:
    return {
        "metadata": {
            "name": name,
            "labels": {
                "pme.io/role": role,
                "topology.kubernetes.io/zone": zone,
            },
        },
        "spec": {"unschedulable": not schedulable},
        "status": {
            "conditions": [
                {"type": "Ready", "status": "True" if ready else "False"}
            ]
        },
    }


def valid_fixture() -> tuple[str, list[dict], dict, str]:
    nodes = [
        make_node("cp-a", "control-plane", "zone-a"),
        make_node("cp-b", "control-plane", "zone-b"),
        make_node("cp-c", "control-plane", "zone-c"),
        make_node("worker-a", "worker", "zone-a"),
        make_node("worker-b", "worker", "zone-b"),
        make_node("worker-c", "worker", "zone-c"),
    ]
    storage = {
        "provisioner": "block.csi.example.net",
        "volumeBindingMode": "WaitForFirstConsumer",
        "reclaimPolicy": "Retain",
        "allowVolumeExpansion": True,
    }
    return "v1.36.7+k3s1", nodes, storage, "[+]etcd ok\n[+]ping ok\n"


class K3sHAPrerequisiteTests(unittest.TestCase):
    def assert_rejected(self, *, version=None, nodes=None, storage=None, readyz=None) -> None:
        base_version, base_nodes, base_storage, base_readyz = valid_fixture()
        with self.assertRaises(PreflightError):
            validate_prerequisites(
                base_version if version is None else version,
                base_nodes if nodes is None else nodes,
                base_storage if storage is None else storage,
                base_readyz if readyz is None else readyz,
            )

    def test_accepts_three_servers_and_workers_across_three_zones(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        result = validate_prerequisites(version, nodes, storage, readyz)
        self.assertEqual(len(result["control_plane"]), 3)
        self.assertEqual(len(result["workers"]), 3)
        self.assertEqual(result["control_plane_zones"], ["zone-a", "zone-b", "zone-c"])

    def test_rejects_old_kubernetes_version(self) -> None:
        self.assert_rejected(version="v1.35.9+k3s1")

    def test_rejects_less_than_three_ready_control_plane_nodes(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        nodes[2]["status"]["conditions"][0]["status"] = "False"
        self.assert_rejected(nodes=nodes)

    def test_rejects_control_plane_nodes_in_fewer_than_three_zones(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        nodes[2]["metadata"]["labels"]["topology.kubernetes.io/zone"] = "zone-b"
        self.assert_rejected(nodes=nodes)

    def test_rejects_less_than_three_schedulable_workers(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        nodes[5]["spec"]["unschedulable"] = True
        self.assert_rejected(nodes=nodes)

    def test_rejects_workers_that_do_not_cover_control_plane_zones(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        nodes[5]["metadata"]["labels"]["topology.kubernetes.io/zone"] = "zone-b"
        self.assert_rejected(nodes=nodes)

    def test_rejects_missing_etcd_readiness(self) -> None:
        self.assert_rejected(readyz="[+]ping ok\n[-]etcd failed\n")

    def test_rejects_local_path_storage(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        storage["provisioner"] = "rancher.io/local-path"
        self.assert_rejected(storage=storage)

    def test_rejects_immediate_binding(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        storage["volumeBindingMode"] = "Immediate"
        self.assert_rejected(storage=storage)

    def test_rejects_delete_reclaim_policy(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        storage["reclaimPolicy"] = "Delete"
        self.assert_rejected(storage=storage)

    def test_rejects_non_expandable_storage(self) -> None:
        version, nodes, storage, readyz = valid_fixture()
        storage["allowVolumeExpansion"] = False
        self.assert_rejected(storage=storage)

    def test_kubectl_is_always_bound_to_the_requested_context(self) -> None:
        completed = SimpleNamespace(stdout="{}", stderr="")
        with patch("check_k3s_ha_prerequisites.subprocess.run", return_value=completed) as run:
            self.assertEqual(kubectl_output("ha-admin", "get", "nodes", "-o", "json"), "{}")
        self.assertEqual(
            run.call_args.args[0],
            ["kubectl", "--context", "ha-admin", "get", "nodes", "-o", "json"],
        )
        self.assertTrue(run.call_args.kwargs["check"])


if __name__ == "__main__":
    unittest.main()
