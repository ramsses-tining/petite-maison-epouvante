#!/usr/bin/env python3
"""Contrôle structurel des manifests Strimzi/KRaft sans accès à un cluster."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "deploy/k3s/kafka-ha"
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
EXPECTED_TOPICS = {
    "orders.created.v1", "orders.created.retry.v1", "orders.created.dlq.v1"
}
EXPECTED_GROUP = "pme-order-audit-v1"


def documents(path: Path) -> list[dict]:
    if not path.is_file():
        raise ValueError(f"Fichier manquant : {path.relative_to(ROOT)}")
    parsed = [item for item in yaml.safe_load_all(path.read_text(encoding="utf-8")) if item]
    if not all(isinstance(item, dict) for item in parsed):
        raise ValueError(f"YAML invalide : {path.relative_to(ROOT)}")
    return parsed


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def main() -> int:
    try:
        namespace = documents(BASE / "namespace.yaml")[0]
        require(namespace["kind"] == "Namespace", "namespace.yaml doit déclarer Namespace.")
        require(namespace["metadata"]["name"] == "pme-messaging", "Namespace attendu : pme-messaging.")
        require(namespace["metadata"].get("labels", {}).get("pod-security.kubernetes.io/enforce") == "restricted",
                "Pod Security restricted requis.")

        cluster = documents(BASE / "kafka.yaml")[0]
        metadata = cluster["metadata"]
        require(cluster["apiVersion"] == "kafka.strimzi.io/v1", "API Strimzi v1 requise.")
        require(cluster["kind"] == "Kafka" and metadata["name"] == "pme-kafka", "Kafka pme-kafka attendu.")
        require(metadata.get("namespace") == "pme-messaging", "Kafka doit être dans pme-messaging.")
        annotations = metadata.get("annotations", {})
        require(annotations.get("strimzi.io/kraft") == "enabled", "Annotation KRaft absente.")
        require(annotations.get("strimzi.io/node-pools") == "enabled", "Annotation node-pools absente.")

        spec = cluster["spec"]
        kafka = spec["kafka"]
        require(kafka.get("version") == "4.3.2", "Kafka 4.3.2 requis.")
        require(bool(DIGEST.search(kafka.get("image", ""))), "Image Kafka doit être épinglée par digest.")
        listeners = kafka.get("listeners", [])
        require(len(listeners) == 1, "Un seul listener interne est attendu.")
        listener = listeners[0]
        require(listener.get("type") == "internal" and listener.get("tls") is True,
                "Listener interne TLS requis.")
        require(listener.get("authentication", {}).get("type") == "scram-sha-512",
                "SCRAM-SHA-512 requis.")
        require(kafka.get("authorization", {}).get("type") == "simple", "ACL simples requises.")
        require(kafka.get("rack", {}).get("topologyKey") == "topology.kubernetes.io/zone",
                "Rack awareness par zone requise.")
        config = kafka.get("config", {})
        for key, value in {
            "default.replication.factor": 3,
            "min.insync.replicas": 2,
            "offsets.topic.replication.factor": 3,
            "transaction.state.log.replication.factor": 3,
            "transaction.state.log.min.isr": 2,
        }.items():
            require(config.get(key) == value, f"Configuration Kafka incorrecte : {key}={value!r}.")
        metrics = kafka.get("metricsConfig", {})
        require(metrics.get("type") == "jmxPrometheusExporter", "JMX Prometheus Exporter requis.")
        require(metrics.get("valueFrom", {}).get("configMapKeyRef", {}).get("name") == "kafka-metrics",
                "ConfigMap de métriques Strimzi absente.")
        exporter = spec.get("kafkaExporter", {})
        require(bool(exporter.get("topicRegex")) and EXPECTED_GROUP in exporter.get("groupRegex", ""),
                "Kafka Exporter doit suivre le groupe d'audit.")
        require(all(item.get("type") == "internal" for item in listeners),
                "Aucun listener externe n'est autorisé.")

        pools = []
        for filename, role, size in (
            ("controllers.yaml", "controller", "10Gi"),
            ("brokers.yaml", "broker", "100Gi"),
        ):
            pool = documents(BASE / filename)[0]
            require(pool["kind"] == "KafkaNodePool", f"{filename} doit déclarer KafkaNodePool.")
            require(pool["metadata"].get("namespace") == "pme-messaging", f"{filename} namespace invalide.")
            require(pool["metadata"].get("labels", {}).get("strimzi.io/cluster") == "pme-kafka",
                    f"{filename} cluster label invalide.")
            pool_spec = pool["spec"]
            require(pool_spec.get("replicas") == 3, f"{filename} doit contenir 3 replicas.")
            require(pool_spec.get("roles") == [role], f"{filename} doit être dédié au rôle {role}.")
            storage = pool_spec.get("storage", {})
            require(storage.get("type") == "jbod", f"{filename} doit utiliser JBOD persistant.")
            volumes = storage.get("volumes", [])
            require(len(volumes) == 1, f"{filename} doit déclarer un volume de données.")
            volume = volumes[0]
            require(volume.get("type") == "persistent-claim" and volume.get("size") == size,
                    f"{filename} volume persistant incorrect.")
            require(volume.get("class") == "pme-ha-block", f"{filename} doit utiliser pme-ha-block.")
            require(volume.get("deleteClaim") is False, f"{filename} ne doit pas supprimer le PVC au retrait d'un nœud.")
            require(volume.get("kraftMetadata") == "shared", f"{filename} doit persister les métadonnées KRaft.")
            constraints = pool_spec.get("template", {}).get("pod", {}).get("topologySpreadConstraints", [])
            require(any(item.get("topologyKey") == "topology.kubernetes.io/zone"
                        and item.get("whenUnsatisfiable") == "DoNotSchedule"
                        and item.get("minDomains") == 3 for item in constraints),
                    f"{filename} doit être réparti sur trois zones.")
            pools.append(pool_spec)
        require(pools[0]["roles"] != pools[1]["roles"], "Les rôles controller et broker doivent être séparés.")

        topics = documents(BASE / "topics.yaml")
        require({item["spec"].get("topicName") for item in topics} == EXPECTED_TOPICS,
                "Les trois topics de commandes doivent être présents.")
        for topic in topics:
            topic_spec = topic["spec"]
            require(topic_spec.get("partitions") == 3, f"Partitions incorrectes pour {topic['metadata']['name']}.")
            require(topic_spec.get("replicas") == 3, f"RF=3 requis pour {topic['metadata']['name']}.")
            require(topic_spec.get("config", {}).get("min.insync.replicas") == "2",
                    f"min ISR=2 requis pour {topic['metadata']['name']}.")

        users = documents(BASE / "users.yaml")
        users_by_name = {item["metadata"]["name"]: item for item in users}
        require(set(users_by_name) == {"pme-outbox-relay", "pme-order-audit-consumer"},
                "Les deux comptes applicatifs attendus sont requis.")
        for name, user in users_by_name.items():
            require(user["spec"].get("authentication", {}).get("type") == "scram-sha-512",
                    f"{name}: SCRAM requis.")
            require(user["spec"].get("authorization", {}).get("type") == "simple",
                    f"{name}: ACL simples requises.")
        relay_acls = users_by_name["pme-outbox-relay"]["spec"]["authorization"]["acls"]
        require(any(acl.get("resource", {}).get("name") == "orders.created.v1"
                    and {"Write", "Describe"}.issubset(set(acl.get("operations", [])))
                    for acl in relay_acls),
                "Le relais doit publier sur le seul topic principal.")
        require(any(acl.get("resource", {}).get("type") == "cluster"
                    and "IdempotentWrite" in acl.get("operations", [])
                    for acl in relay_acls),
                "Le relais idempotent doit disposer de l'ACL IdempotentWrite.")
        consumer_acls = users_by_name["pme-order-audit-consumer"]["spec"]["authorization"]["acls"]
        require(any(acl.get("resource", {}).get("type") == "group"
                    and acl.get("resource", {}).get("name") == EXPECTED_GROUP
                    and "Read" in acl.get("operations", [])
                    for acl in consumer_acls),
                "Le consommateur doit avoir accès à son consumer group.")
        for topic in EXPECTED_TOPICS:
            require(any(acl.get("resource", {}).get("type") == "topic"
                        and acl.get("resource", {}).get("name") == topic for acl in consumer_acls),
                    f"ACL consommateur manquante pour {topic}.")
        require(any(acl.get("resource", {}).get("type") == "cluster"
                    and "IdempotentWrite" in acl.get("operations", [])
                    for acl in consumer_acls),
                "Le producteur retry/DLQ idempotent doit disposer de l'ACL IdempotentWrite.")

        policy = documents(BASE / "network-policy.yaml")[0]
        require(policy["kind"] == "NetworkPolicy", "NetworkPolicy Kafka obligatoire.")
        rules = policy.get("spec", {}).get("ingress", [])
        require(any(any(src.get("namespaceSelector", {}).get("matchLabels", {}).get(
                        "kubernetes.io/metadata.name") == "pme-app" for src in rule.get("from", []))
                    and any(port.get("port") == 9093 for port in rule.get("ports", []))
                    for rule in rules),
                "Le listener métier TLS 9093 doit être limité au namespace pme-app.")
        require(any(any(src.get("namespaceSelector", {}).get("matchLabels", {}).get(
                        "kubernetes.io/metadata.name") == "pme-observability" for src in rule.get("from", []))
                    and any(port.get("port") == 9404 for port in rule.get("ports", []))
                    for rule in rules),
                "Les métriques doivent être limitées au namespace pme-observability.")

        # Seuls les fichiers Kubernetes sont traités comme manifests. Le fichier
        # prometheus-scrape-example.yaml est volontairement un fragment Prometheus
        # (liste de scrape_configs), non une ressource Kubernetes/Kustomize.
        manifest_paths = (
            "namespace.yaml",
            "kafka-metrics-config.yaml",
            "kafka.yaml",
            "controllers.yaml",
            "brokers.yaml",
            "topics.yaml",
            "users.yaml",
            "network-policy.yaml",
        )
        secrets = []
        for filename in manifest_paths:
            for item in documents(BASE / filename):
                if item.get("kind") == "Secret":
                    secrets.append(filename)
        scrape_path = BASE / "prometheus-scrape-example.yaml"
        scrape_jobs = yaml.safe_load(scrape_path.read_text(encoding="utf-8"))
        require(isinstance(scrape_jobs, list), "L'exemple Prometheus doit être une liste scrape_configs.")
        job_names = {job.get("job_name") for job in scrape_jobs if isinstance(job, dict)}
        require(
            {"pme-kafka-strimzi", "pme-kafka-exporter"}.issubset(job_names),
            "Les jobs de scrape Strimzi et Kafka Exporter doivent être présents.",
        )
        require(not secrets, f"Aucun Secret ne doit être commité : {secrets!r}")
        metrics_content = (BASE / "kafka-metrics-config.yaml").read_text(encoding="utf-8")
        require("kafka.server<type=raft-metrics>" in metrics_content, "Règles de métriques KRaft absentes.")
        require("kafka.server<type=socket-server-metrics" in metrics_content,
                "Règles de métriques réseau absentes.")

        dashboard_path = ROOT / "infra/observability/grafana/dashboards/pme-kafka-strimzi-ha.json"
        dashboard = json.loads(dashboard_path.read_text(encoding="utf-8"))
        require(dashboard.get("uid") == "pmeKafkaStrimziHa", "UID Grafana Kafka HA incorrect.")
        require(dashboard.get("title") == "PME - Kafka Strimzi HA", "Titre Grafana Kafka HA incorrect.")
        panels = dashboard.get("panels", [])
        require(len(panels) >= 10, "Le dashboard Kafka HA doit exposer au moins 10 panneaux.")
        panel_ids = [panel.get("id") for panel in panels]
        require(len(panel_ids) == len(set(panel_ids)), "Les identifiants de panneaux Grafana doivent être uniques.")
        expressions = [
            target.get("expr", "")
            for panel in panels
            for target in panel.get("targets", [])
        ]
        for metric in (
            "kafka_server_replicamanager_underreplicatedpartitions",
            "kafka_controller_kafkacontroller_activecontrollercount",
            "kafka_cluster_partition_underminisr",
            "kafka_consumergroup_lag",
            "kafka_server_brokertopicmetrics_messagesinpersec_total",
        ):
            require(any(metric in expression for expression in expressions),
                    f"Métrique absente du dashboard Grafana Kafka HA : {metric}.")

        print("Strimzi HA validé : Kafka 4.3.2/KRaft, 3 contrôleurs + 3 brokers dédiés.")
        print("PVC zonaux, RF=3/min ISR=2, TLS/SCRAM, ACL ciblées, NetworkPolicy et métriques contrôlés.")
        print("Aucun Secret en Git ; validation statique uniquement, aucun cluster n'a été créé.")
        return 0
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"Échec du contrôle Kafka HA : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
