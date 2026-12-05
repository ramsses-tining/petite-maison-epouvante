#!/usr/bin/env python3
"""Vérifie le contrat de configuration des clients Python vers Kafka Strimzi."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "deploy/k3s/kafka-clients"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def main() -> int:
    try:
        kustomization = yaml.safe_load(
            (BASE / "kustomization.yaml").read_text(encoding="utf-8")
        )
        require(kustomization.get("kind") == "Kustomization", "Kustomize client requis.")
        require(kustomization.get("namespace") == "pme-app", "Namespace client pme-app requis.")
        require(
            set(kustomization.get("resources", [])) == {"namespace.yaml", "client-config.yaml"},
            "La couche client ne doit déclarer que namespace et ConfigMap.",
        )

        namespace = yaml.safe_load((BASE / "namespace.yaml").read_text(encoding="utf-8"))
        require(namespace.get("kind") == "Namespace", "namespace.yaml doit déclarer Namespace.")
        require(namespace.get("metadata", {}).get("name") == "pme-app", "Namespace pme-app requis.")
        labels = namespace.get("metadata", {}).get("labels", {})
        require(
            labels.get("pod-security.kubernetes.io/enforce") == "restricted",
            "Pod Security restricted requis dans pme-app.",
        )

        resource = yaml.safe_load((BASE / "client-config.yaml").read_text(encoding="utf-8"))
        require(resource.get("kind") == "ConfigMap", "La configuration client doit être une ConfigMap.")
        require(resource.get("metadata", {}).get("namespace") == "pme-app", "ConfigMap hors du namespace pme-app.")
        require(resource.get("metadata", {}).get("name") == "pme-kafka-client-config", "Nom ConfigMap incorrect.")
        data = resource.get("data", {})
        expected = {
            "KAFKA_BOOTSTRAP_SERVERS": "pme-kafka-kafka-bootstrap.pme-messaging.svc.cluster.local:9093",
            "KAFKA_SECURITY_PROTOCOL": "SASL_SSL",
            "KAFKA_SASL_MECHANISM": "SCRAM-SHA-512",
            "KAFKA_SSL_CA_FILE": "/var/run/secrets/kafka/tls/ca.crt",
            "KAFKA_SASL_CREDENTIALS_FILE": "/var/run/secrets/kafka/auth/password",
            "KAFKA_TOPIC_ORDERS_CREATED": "orders.created.v1",
            "KAFKA_TOPIC_ORDERS_RETRY": "orders.created.retry.v1",
            "KAFKA_TOPIC_ORDERS_DLQ": "orders.created.dlq.v1",
            "KAFKA_CONSUMER_GROUP": "pme-order-audit-v1",
        }
        for key, value in expected.items():
            require(data.get(key) == value, f"Configuration Kafka client incorrecte : {key}.")
        forbidden = {"KAFKA_SASL_USERNAME", "KAFKA_SASL_PASSWORD", "password", "sasl_plain_password"}
        require(not forbidden.intersection(data), "Aucun username/password ne doit être écrit dans la ConfigMap.")
        require(
            not any("PASSWORD" in key for key in data),
            "Aucune clé ConfigMap ne doit ressembler à un champ de mot de passe.",
        )

        script = (ROOT / "scripts/sync_k3s_kafka_client_secrets.sh").read_text(encoding="utf-8")
        require("umask 077" in script, "Le script de copie doit protéger ses fichiers temporaires.")
        require("--from-file=password=" in script, "Le Secret client doit être construit à partir d'un fichier.")
        require("--from-literal" not in script, "Les secrets ne doivent jamais être transmis en argument littéral.")
        require("KAFKA_CLUSTER_NAME:-pme-kafka" in script and "-cluster-ca-cert" in script and "ca.crt" in script, "La CA de cluster doit être extraite.")
        require('decode_secret_key "pme-outbox-relay" "password"' in script, "Mot de passe Outbox Strimzi non synchronisé.")
        require('decode_secret_key "pme-order-audit-consumer" "password"' in script, "Mot de passe consumer Strimzi non synchronisé.")
        require("set +x" in script, "Le script doit désactiver la trace shell.")
        require("PME_KUBE_CONTEXT" in script and "command kubectl --context" in script, "Le script doit imposer un contexte Kubernetes explicite.")

        print("Kafka clients K3s validés : SASL_SSL, SCRAM-SHA-512, CA vérifiée et Secrets montés depuis des fichiers.")
        print("Aucun username/password ni objet Secret n'est versionné dans cette couche.")
        return 0
    except (OSError, AttributeError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"Échec du contrôle Kafka clients : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
