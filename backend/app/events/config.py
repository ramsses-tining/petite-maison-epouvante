"""Configuration Kafka partagée par les workers."""

import ssl
from os import environ
from pathlib import Path


def get_bootstrap_servers(default: str = "localhost:9092") -> list[str]:
    """Lire les brokers Kafka, séparés par des virgules."""
    value = environ.get("KAFKA_BOOTSTRAP_SERVERS", default)
    servers = [item.strip() for item in value.split(",") if item.strip()]
    if not servers:
        raise ValueError("KAFKA_BOOTSTRAP_SERVERS ne contient aucun broker.")
    return servers


def get_security_config() -> dict[str, object]:
    """Construire la configuration Kafka locale ou SASL_SSL/SCRAM sans secret en variable.

    PLAINTEXT reste la valeur par défaut pour Compose et le laboratoire de
    démonstration. La cible K3s demande explicitement SASL_SSL et lit le mot de
    passe depuis un fichier projeté par Kubernetes.
    """
    protocol = environ.get("KAFKA_SECURITY_PROTOCOL", "PLAINTEXT").strip().upper()
    if protocol == "PLAINTEXT":
        return {"security_protocol": "PLAINTEXT"}
    if protocol != "SASL_SSL":
        raise ValueError("KAFKA_SECURITY_PROTOCOL doit être PLAINTEXT ou SASL_SSL.")

    mechanism = environ.get("KAFKA_SASL_MECHANISM", "SCRAM-SHA-512").strip()
    if mechanism != "SCRAM-SHA-512":
        raise ValueError("Seul le mécanisme Kafka SCRAM-SHA-512 est autorisé en SASL_SSL.")

    username = environ.get("KAFKA_SASL_USERNAME", "").strip()
    if not username:
        raise ValueError("KAFKA_SASL_USERNAME est requis en mode SASL_SSL.")

    if "KAFKA_SASL_PASSWORD" in environ:
        raise ValueError(
            "Ne pas fournir KAFKA_SASL_PASSWORD en clair ; utiliser KAFKA_SASL_CREDENTIALS_FILE."
        )

    password_path = Path(
        environ.get(
            "KAFKA_SASL_CREDENTIALS_FILE",
            "/var/run/secrets/kafka/auth/password",
        )
    )
    try:
        password_bytes = password_path.read_bytes()
    except OSError as exc:
        raise ValueError("Le fichier de mot de passe Kafka est absent ou illisible.") from exc
    password_bytes = password_bytes.rstrip(b"\r\n")
    if not password_bytes:
        raise ValueError("Le fichier de mot de passe Kafka est vide.")
    try:
        password = password_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("Le fichier de mot de passe Kafka doit être encodé en UTF-8.") from exc

    ca_path = Path(
        environ.get(
            "KAFKA_SSL_CA_FILE",
            "/var/run/secrets/kafka/tls/ca.crt",
        )
    )
    try:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(ca_path))
    except (OSError, ssl.SSLError, ValueError) as exc:
        raise ValueError("Le certificat CA Kafka est absent, illisible ou invalide.") from exc

    return {
        "security_protocol": "SASL_SSL",
        "sasl_mechanism": mechanism,
        "sasl_plain_username": username,
        "sasl_plain_password": password,
        "ssl_cafile": str(ca_path),
        "ssl_check_hostname": True,
    }


def get_orders_topic() -> str:
    """Retourner le topic principal des commandes."""
    return environ.get("KAFKA_TOPIC_ORDERS_CREATED", "orders.created.v1")


def get_retry_topic() -> str:
    """Retourner le topic de reprise."""
    return environ.get("KAFKA_TOPIC_ORDERS_RETRY", "orders.created.retry.v1")


def get_dead_letter_topic() -> str:
    """Retourner le topic des messages non traitables."""
    return environ.get("KAFKA_TOPIC_ORDERS_DLQ", "orders.created.dlq.v1")


def get_consumer_group() -> str:
    """Retourner le consumer group du traitement d'audit."""
    return environ.get("KAFKA_CONSUMER_GROUP", "pme-order-audit-v1")
