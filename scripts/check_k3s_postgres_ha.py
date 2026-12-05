#!/usr/bin/env python3
"""Contrôle structurel des manifests CNPG/Barman ; ne contacte aucun cluster."""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "deploy/k3s/postgres-ha"
RECOVERY = BASE / "recovery"
PLUGIN = "barman-cloud.cloudnative-pg.io"
IMAGE_DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")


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
        require(namespace["kind"] == "Namespace", "namespace.yaml doit déclarer Namespace pme-data.")
        require(namespace["metadata"]["name"] == "pme-data", "Namespace attendu : pme-data.")
        labels = namespace["metadata"].get("labels", {})
        require(
            labels.get("pod-security.kubernetes.io/enforce") == "restricted",
            "Le namespace pme-data doit appliquer le profil Pod Security restricted.",
        )

        catalog = documents(BASE / "postgresql-image-catalog.yaml")[0]
        require(catalog["kind"] == "ClusterImageCatalog", "Le catalogue doit être cluster-scoped.")
        require(catalog["metadata"]["name"] == "pme-postgresql-minimal-trixie", "Nom du catalogue inattendu.")
        catalog_images = catalog["spec"]["images"]
        pg18 = [entry for entry in catalog_images if entry.get("major") == 18]
        require(len(pg18) == 1, "Le catalogue doit fournir une seule image PostgreSQL 18.")
        pg_image = pg18[0].get("image", "")
        require("postgresql:18.7-" in pg_image, "La version PostgreSQL attendue est 18.7.")
        require(bool(IMAGE_DIGEST.search(pg_image)), "L'image PostgreSQL doit être épinglée par digest.")

        cluster = documents(BASE / "cluster.yaml")[0]
        require(cluster["apiVersion"] == "postgresql.cnpg.io/v1", "API CNPG inattendue.")
        require(cluster["kind"] == "Cluster", "cluster.yaml doit déclarer Cluster.")
        require(cluster["metadata"]["namespace"] == "pme-data", "Cluster dans pme-data requis.")
        spec = cluster["spec"]
        require(spec.get("instances") == 3, "Le cluster PostgreSQL HA doit avoir exactement 3 instances.")
        image_ref = spec.get("imageCatalogRef", {})
        require(
            image_ref.get("kind") == "ClusterImageCatalog"
            and image_ref.get("name") == "pme-postgresql-minimal-trixie"
            and image_ref.get("major") == 18,
            "Le cluster doit référencer le catalogue PostgreSQL 18.7.",
        )
        storage = spec.get("storage", {})
        require(storage.get("storageClass") == "pme-ha-block", "StorageClass pme-ha-block obligatoire.")
        require(storage.get("size") == "20Gi", "Le volume PostgreSQL initial attendu est 20Gi.")
        affinity = spec.get("affinity", {})
        require(
            affinity.get("podAntiAffinityType") == "required",
            "Anti-affinité obligatoire entre les instances PostgreSQL requise.",
        )
        spread = spec.get("topologySpreadConstraints", [])
        require(
            any(
                item.get("topologyKey") == "topology.kubernetes.io/zone"
                and item.get("whenUnsatisfiable") == "DoNotSchedule"
                and item.get("minDomains") == 3
                for item in spread
            ),
            "La répartition stricte sur trois zones est obligatoire.",
        )
        initdb = spec.get("bootstrap", {}).get("initdb", {})
        require(initdb.get("database") == "petite_maison", "Base métier attendue : petite_maison.")
        require(initdb.get("owner") == "pme_app", "Utilisateur applicatif attendu : pme_app.")
        require(initdb.get("secret", {}).get("name") == "pme-postgres-app", "Secret applicatif hors Git requis.")
        plugins = spec.get("plugins", [])
        require(
            any(
                item.get("name") == PLUGIN
                and item.get("isWALArchiver") is True
                and item.get("parameters", {}).get("barmanObjectName") == "pme-postgres-backup"
                for item in plugins
            ),
            "Le plugin Barman doit archiver les WAL vers pme-postgres-backup.",
        )

        stores = documents(BASE / "object-stores.yaml")
        require(len(stores) == 2, "Deux ObjectStore distincts (écriture et restauration) sont requis.")
        stores_by_name = {item["metadata"]["name"]: item for item in stores}
        require(set(stores_by_name) == {"pme-postgres-backup", "pme-postgres-restore"}, "Noms ObjectStore inattendus.")
        for name, secret in (
            ("pme-postgres-backup", "pme-postgres-s3-write"),
            ("pme-postgres-restore", "pme-postgres-s3-read"),
        ):
            store = stores_by_name[name]
            config = store["spec"]["configuration"]
            require(config.get("destinationPath") == "s3://REPLACE-BUCKET/pme/postgresql", "Le bucket modèle doit rester un placeholder dans Git.")
            require(
                config.get("s3Credentials", {}).get("accessKeyId", {}).get("name") == secret
                and config.get("s3Credentials", {}).get("secretAccessKey", {}).get("name") == secret,
                f"{name} doit référencer son secret {secret}.",
            )
            require(store["spec"].get("retentionPolicy") == "30d", f"Rétention {name} attendue : 30d.")

        schedule = documents(BASE / "scheduled-backup.yaml")[0]
        require(schedule["kind"] == "ScheduledBackup", "ScheduledBackup manquant.")
        backup_spec = schedule["spec"]
        require(backup_spec.get("cluster", {}).get("name") == "pme-postgres-ha", "ScheduledBackup doit cibler pme-postgres-ha.")
        require(backup_spec.get("method") == "plugin", "Les sauvegardes doivent utiliser la méthode plugin.")
        require(backup_spec.get("pluginConfiguration", {}).get("name") == PLUGIN, "Plugin Barman non référencé par ScheduledBackup.")
        require(backup_spec.get("schedule") == "0 0 2 * * *", "Sauvegarde quotidienne attendue à 02:00.")

        recovery = documents(RECOVERY / "cluster-restore-example.yaml")[0]
        recovery_spec = recovery["spec"]
        require(recovery["kind"] == "Cluster", "La restauration doit créer un nouveau Cluster.")
        require(recovery["metadata"]["name"] == "pme-postgres-restore", "Nom du cluster de restauration inattendu.")
        require(
            recovery_spec.get("bootstrap", {}).get("recovery", {}).get("source") == "pme-postgres-source",
            "La restauration doit référencer le cluster source externe.",
        )
        external = recovery_spec.get("externalClusters", [])
        require(
            any(
                item.get("name") == "pme-postgres-source"
                and item.get("plugin", {}).get("name") == PLUGIN
                and item.get("plugin", {}).get("parameters", {}).get("barmanObjectName") == "pme-postgres-restore"
                and item.get("plugin", {}).get("parameters", {}).get("serverName") == "pme-postgres-ha"
                for item in external
            ),
            "La restauration doit lire le backup/WAL du cluster source via l'ObjectStore read-only.",
        )
        require(
            any(
                item.get("name") == PLUGIN
                and item.get("isWALArchiver") is True
                and item.get("parameters", {}).get("barmanObjectName") == "pme-postgres-backup"
                for item in recovery_spec.get("plugins", [])
            ),
            "Le cluster restauré doit pouvoir recommencer à archiver ses propres WAL.",
        )

        all_yaml = sorted(BASE.rglob("*.yaml"))
        secret_kinds = []
        for path in all_yaml:
            for item in documents(path):
                if item.get("kind") == "Secret":
                    secret_kinds.append(str(path.relative_to(ROOT)))
        require(not secret_kinds, f"Aucun Secret contenant des identifiants ne doit être commité : {secret_kinds!r}")

        print("CNPG HA validé : 3 instances, anti-affinité, 3 zones et StorageClass CSI obligatoire.")
        print("PostgreSQL 18.7 épinglé par digest ; Barman Cloud, WAL, backup quotidien et restauration distincte.")
        print("Aucun Secret ni identifiant S3 n'est présent dans les manifests.")
        print("Contrôle statique uniquement : aucun cluster, bucket ou backup réel n'a été créé.")
        return 0
    except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError) as exc:
        print(f"Échec du contrôle PostgreSQL HA : {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
