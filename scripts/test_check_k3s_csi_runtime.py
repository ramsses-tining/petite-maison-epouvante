#!/usr/bin/env python3
"""Unit tests for the read-only K3s CSI runtime checker."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from check_k3s_csi_runtime import (
    DEFAULT_TOPOLOGY_KEY,
    StorageCheckError,
    kubectl_output,
    validate_driver_topology,
    validate_workload_volumes,
)


def make_worker(name: str, zone: str, csi_zone: str | None = None) -> dict:
    key = DEFAULT_TOPOLOGY_KEY
    return {
        "metadata": {
            "name": name,
            "labels": {
                "pme.io/role": "worker",
                key: zone,
                "topology.example.csi/zone": csi_zone or zone,
            },
        },
        "spec": {"unschedulable": False},
        "status": {"conditions": [{"type": "Ready", "status": "True"}]},
    }


def valid_driver_fixture() -> tuple[dict, list[dict], dict, list[dict]]:
    workers = [make_worker("worker-a", "zone-a"), make_worker("worker-b", "zone-b"), make_worker("worker-c", "zone-c")]
    storage = {
        "provisioner": "block.csi.example.net",
        "volumeBindingMode": "WaitForFirstConsumer",
        "reclaimPolicy": "Retain",
        "allowVolumeExpansion": True,
    }
    driver = {"metadata": {"name": "block.csi.example.net"}, "spec": {"attachRequired": True}}
    csinodes = [
        {
            "metadata": {"name": name},
            "spec": {
                "drivers": [
                    {
                        "name": "block.csi.example.net",
                        "nodeID": f"provider-{name}",
                        "topologyKeys": [DEFAULT_TOPOLOGY_KEY],
                    }
                ]
            },
        }
        for name in ("worker-a", "worker-b", "worker-c")
    ]
    return storage, workers, driver, csinodes


def make_pvc(namespace: str, name: str, pv_name: str, *, phase: str = "Bound") -> dict:
    return {
        "metadata": {"name": name, "namespace": namespace},
        "spec": {"storageClassName": "pme-ha-block", "volumeName": pv_name},
        "status": {"phase": phase},
    }


def make_pv(name: str, namespace: str, claim: str, driver: str = "block.csi.example.net") -> dict:
    suffix = name.rsplit("-", 1)[-1]
    zone = f"zone-{suffix}" if suffix in {"a", "b", "c"} else suffix
    return {
        "metadata": {"name": name},
        "spec": {
            "storageClassName": "pme-ha-block",
            "persistentVolumeReclaimPolicy": "Retain",
            "csi": {"driver": driver, "volumeHandle": f"handle-{name}"},
            "claimRef": {"namespace": namespace, "name": claim},
            "nodeAffinity": {
                "required": {
                    "nodeSelectorTerms": [
                        {
                            "matchExpressions": [
                                {
                                    "key": DEFAULT_TOPOLOGY_KEY,
                                    "operator": "In",
                                    "values": [zone],
                                }
                            ]
                        }
                    ]
                }
            },
        },
    }


class K3sCSIRuntimeTests(unittest.TestCase):
    def assert_driver_rejected(self, *, storage=None, workers=None, driver=None, csinodes=None, topology_key=DEFAULT_TOPOLOGY_KEY) -> None:
        base_storage, base_workers, base_driver, base_csinodes = valid_driver_fixture()
        with self.assertRaises(StorageCheckError):
            validate_driver_topology(
                base_storage if storage is None else storage,
                base_workers if workers is None else workers,
                base_driver if driver is None else driver,
                base_csinodes if csinodes is None else csinodes,
                topology_key,
            )

    def test_accepts_csi_registered_on_three_workers_in_three_zones(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        result = validate_driver_topology(storage, workers, driver, csinodes)
        self.assertEqual(len(result["registered_nodes"]), 3)
        self.assertEqual(result["kubernetes_zones"], ["zone-a", "zone-b", "zone-c"])

    def test_accepts_provider_specific_topology_key_mapped_to_standard_zones(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        key = "topology.example.csi/zone"
        for worker in workers:
            worker["metadata"]["labels"][key] = f"provider-{worker['metadata']['labels'][DEFAULT_TOPOLOGY_KEY]}"
        for item in csinodes:
            item["spec"]["drivers"][0]["topologyKeys"] = [key]
        result = validate_driver_topology(storage, workers, driver, csinodes, key)
        self.assertEqual(result["csi_zones"], ["provider-zone-a", "provider-zone-b", "provider-zone-c"])

    def test_rejects_local_path(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        storage["provisioner"] = "rancher.io/local-path"
        self.assert_driver_rejected(storage=storage)

    def test_rejects_immediate_binding(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        storage["volumeBindingMode"] = "Immediate"
        self.assert_driver_rejected(storage=storage)

    def test_rejects_delete_reclaim_policy(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        storage["reclaimPolicy"] = "Delete"
        self.assert_driver_rejected(storage=storage)

    def test_rejects_disabled_expansion(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        storage["allowVolumeExpansion"] = False
        self.assert_driver_rejected(storage=storage)

    def test_rejects_csidriver_name_not_matching_storage_class(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        driver["metadata"]["name"] = "different.csi.example.net"
        self.assert_driver_rejected(driver=driver)

    def test_rejects_less_than_three_ready_schedulable_workers(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        workers[2]["status"]["conditions"][0]["status"] = "False"
        self.assert_driver_rejected(workers=workers)

    def test_rejects_duplicate_csi_zones(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        workers[2]["metadata"]["labels"]["topology.example.csi/zone"] = "zone-b"
        self.assert_driver_rejected(workers=workers, topology_key="topology.example.csi/zone")

    def test_rejects_non_bijective_mapping_between_zone_labels(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        workers[2]["metadata"]["labels"][DEFAULT_TOPOLOGY_KEY] = "zone-a"
        self.assert_driver_rejected(workers=workers)

    def test_rejects_missing_csinode(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        csinodes.pop()
        self.assert_driver_rejected(csinodes=csinodes)

    def test_rejects_driver_not_registered_on_worker(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        csinodes[1]["spec"]["drivers"] = []
        self.assert_driver_rejected(csinodes=csinodes)

    def test_rejects_missing_csi_node_id(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        csinodes[0]["spec"]["drivers"][0]["nodeID"] = ""
        self.assert_driver_rejected(csinodes=csinodes)

    def test_rejects_missing_csi_topology_key(self) -> None:
        storage, workers, driver, csinodes = valid_driver_fixture()
        csinodes[0]["spec"]["drivers"][0]["topologyKeys"] = []
        self.assert_driver_rejected(csinodes=csinodes)

    def test_accepts_three_postgres_and_six_kafka_bound_csi_volumes(self) -> None:
        data_claims = [make_pvc("pme-data", f"pg-{i}", f"pv-pg-zone-{zone}") for i, zone in enumerate("abc")]
        kafka_claims = []
        kafka_pvs = []
        for i, zone in enumerate("abcabc"):
            pv_name = f"pv-kafka-{i}-zone-{zone}"
            kafka_claims.append(make_pvc("pme-messaging", f"kafka-{i}", pv_name))
            kafka_pvs.append(make_pv(pv_name, "pme-messaging", f"kafka-{i}"))
        pvs = [
            make_pv(f"pv-pg-zone-{zone}", "pme-data", f"pg-{i}")
            for i, zone in enumerate("abc")
        ] + kafka_pvs
        result = validate_workload_volumes(
            {"items": data_claims},
            {"items": kafka_claims},
            {"items": pvs},
            "block.csi.example.net",
            known_topology_values={"zone-a", "zone-b", "zone-c"},
        )
        self.assertEqual(result["pvc_counts"], {"pme-data": 3, "pme-messaging": 6})
        self.assertEqual(len(result["bound_csi_pvs"]), 9)

    def test_rejects_unbound_pvc(self) -> None:
        data_claims = [make_pvc("pme-data", "pg-1", "pv-pg-zone-a", phase="Pending")]
        with self.assertRaises(StorageCheckError):
            validate_workload_volumes(
                {"items": data_claims},
                {"items": []},
                {"items": []},
                "block.csi.example.net",
            )

    def test_rejects_pv_with_wrong_csi_driver(self) -> None:
        data_claims = [make_pvc("pme-data", "pg-1", "pv-pg-zone-a")]
        wrong_pv = make_pv("pv-pg-zone-a", "pme-data", "pg-1", "other.csi.example.net")
        with self.assertRaises(StorageCheckError):
            validate_workload_volumes(
                {"items": data_claims},
                {"items": []},
                {"items": [wrong_pv]},
                "block.csi.example.net",
            )

    def test_rejects_pv_without_retain(self) -> None:
        data_claims = [make_pvc("pme-data", "pg-1", "pv-pg-zone-a")]
        pv = make_pv("pv-pg-zone-a", "pme-data", "pg-1")
        pv["spec"]["persistentVolumeReclaimPolicy"] = "Delete"
        with self.assertRaises(StorageCheckError):
            validate_workload_volumes(
                {"items": data_claims},
                {"items": []},
                {"items": [pv]},
                "block.csi.example.net",
            )

    def test_kubectl_is_always_bound_to_the_requested_context(self) -> None:
        completed = SimpleNamespace(stdout="{}")
        with patch("check_k3s_csi_runtime.subprocess.run", return_value=completed) as run:
            self.assertEqual(kubectl_output("ha-admin", "get", "csinode", "-o", "json"), "{}")
        self.assertEqual(
            run.call_args.args[0],
            ["kubectl", "--context", "ha-admin", "get", "csinode", "-o", "json"],
        )
        self.assertTrue(run.call_args.kwargs["check"])


if __name__ == "__main__":
    unittest.main()
