from __future__ import annotations

import unittest

from check_k3d_lab_topology import (
    LabTopologyError,
    validate_topology,
    validate_workload_placement,
)


def make_node(name: str, role: str, zone: str) -> dict:
    labels = {
        "pme.io/role": role,
        "topology.kubernetes.io/zone": zone,
    }
    if role == "control-plane":
        labels["node-role.kubernetes.io/etcd"] = ""
    return {
        "metadata": {"name": name, "labels": labels},
        "spec": {},
        "status": {
            "conditions": [{"type": "Ready", "status": "True"}],
        },
    }


def make_pod(name: str, app: str, node: str) -> dict:
    return {
        "metadata": {
            "name": name,
            "labels": {"app.kubernetes.io/name": app},
        },
        "spec": {"nodeName": node},
        "status": {
            "phase": "Running",
            "conditions": [{"type": "Ready", "status": "True"}],
        },
    }


class ValidateTopologyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.nodes = [
            make_node("server-0", "control-plane", "lab-zone-1"),
            make_node("server-1", "control-plane", "lab-zone-2"),
            make_node("server-2", "control-plane", "lab-zone-3"),
            make_node("agent-0", "worker", "lab-zone-1"),
            make_node("agent-1", "worker", "lab-zone-2"),
            make_node("agent-2", "worker", "lab-zone-3"),
        ]

    def test_accepts_three_servers_and_three_workers(self) -> None:
        result = validate_topology("v1.36.7+k3s1", self.nodes, "[+]etcd ok", 3, 3)
        self.assertEqual(len(result["control_plane"]), 3)
        self.assertEqual(len(result["workers"]), 3)
        self.assertTrue(result["etcd_ready"])

    def test_rejects_single_server_topology(self) -> None:
        with self.assertRaises(LabTopologyError):
            validate_topology("v1.36.7+k3s1", self.nodes[:1], "[+]etcd ok", 3, 0)

    def test_rejects_missing_etcd_readiness(self) -> None:
        with self.assertRaises(LabTopologyError):
            validate_topology("v1.36.7+k3s1", self.nodes, "[+]api ok", 3, 3)

    def test_rejects_collapsed_worker_zones(self) -> None:
        nodes = self.nodes[:3] + [
            make_node("agent-0", "worker", "lab-zone-1"),
            make_node("agent-1", "worker", "lab-zone-1"),
            make_node("agent-2", "worker", "lab-zone-1"),
        ]
        with self.assertRaises(LabTopologyError):
            validate_topology("v1.36.7+k3s1", nodes, "[+]etcd ok", 3, 3)

    def test_accepts_ci_profile_with_one_agent(self) -> None:
        result = validate_topology("v1.36.7+k3s1", self.nodes[:4], "[+]etcd ok", 3, 1)
        self.assertEqual(len(result["workers"]), 1)

    def test_accepts_single_server_sqlite_profile(self) -> None:
        server = make_node("server-0", "control-plane", "lab-zone-1")
        server["metadata"]["labels"].pop("node-role.kubernetes.io/etcd")
        worker = make_node("agent-0", "worker", "lab-zone-1")
        result = validate_topology(
            "v1.36.7+k3s1",
            [server, worker],
            "[+]api ok",
            expected_servers=1,
            expected_agents=1,
            require_etcd=False,
        )
        self.assertEqual(result["control_plane"], ["server-0"])
        self.assertEqual(result["workers"], ["agent-0"])
        self.assertFalse(result["etcd_ready"])


class ValidateWorkloadPlacementTests(unittest.TestCase):
    def setUp(self) -> None:
        self.nodes = [
            make_node("server-0", "control-plane", "lab-zone-1"),
            make_node("server-1", "control-plane", "lab-zone-2"),
            make_node("server-2", "control-plane", "lab-zone-3"),
            make_node("agent-0", "worker", "lab-zone-1"),
            make_node("agent-1", "worker", "lab-zone-2"),
            make_node("agent-2", "worker", "lab-zone-3"),
        ]
        self.pods = []
        for app in ("api", "frontend", "outbox-relay", "order-audit-consumer"):
            self.pods.extend(
                [
                    make_pod(f"{app}-a", app, "agent-0"),
                    make_pod(f"{app}-b", app, "agent-1"),
                ]
            )
        self.pods.append(make_pod("postgres-0", "postgres", "agent-2"))

    def test_accepts_worker_placement_and_spread(self) -> None:
        result = validate_workload_placement(self.nodes, self.pods, 3)
        self.assertEqual(result["api"], 2)
        self.assertEqual(result["frontend"], 2)

    def test_rejects_application_pod_on_control_plane(self) -> None:
        pods = list(self.pods)
        pods[0] = make_pod("api-a", "api", "server-0")
        with self.assertRaises(LabTopologyError):
            validate_workload_placement(self.nodes, pods, 3)

    def test_rejects_replicas_on_one_worker_when_two_are_available(self) -> None:
        pods = list(self.pods)
        pods[1] = make_pod("api-b", "api", "agent-0")
        with self.assertRaises(LabTopologyError):
            validate_workload_placement(self.nodes, pods, 3)

    def test_accepts_one_replica_per_service_on_one_worker(self) -> None:
        server = make_node("server-0", "control-plane", "lab-zone-1")
        server["metadata"]["labels"].pop("node-role.kubernetes.io/etcd")
        worker = make_node("agent-0", "worker", "lab-zone-1")
        nodes = [server, worker]
        apps = ("api", "frontend", "outbox-relay", "order-audit-consumer")
        pods = [make_pod(f"{app}-0", app, "agent-0") for app in apps]
        pods.append(make_pod("postgres-0", "postgres", "agent-0"))
        result = validate_workload_placement(nodes, pods, expected_agents=1, expected_replicas=1)
        self.assertEqual(result, {app: 1 for app in apps})


if __name__ == "__main__":
    unittest.main()
