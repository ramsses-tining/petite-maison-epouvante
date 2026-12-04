#!/usr/bin/env bash
# Vérifie le chiffrement réel de la session API -> PostgreSQL et le rejet des connexions non autorisées.
set -Eeuo pipefail

ROOT_DIR="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT_DIR"
export COMPOSE_FILE="compose.yaml:compose.mtls.yaml"

docker compose exec -T api python - <<'PY'
import os

import psycopg
from sqlalchemy import text

from app.db.session import engine

with engine.connect() as connection:
    row = connection.execute(
        text(
            "SELECT ssl, version FROM pg_stat_ssl "
            "WHERE pid = pg_backend_pid()"
        )
    ).one()

if row.ssl is not True:
    raise SystemExit("Échec : la session API -> PostgreSQL n'utilise pas TLS.")
if row.version not in {"TLSv1.2", "TLSv1.3"}:
    raise SystemExit(f"Version TLS inattendue : {row.version!r}")
print(f"Connexion API -> PostgreSQL chiffrée : {row.version}.")

base = {
    "host": "db",
    "port": 5432,
    "dbname": os.environ["POSTGRES_DB"],
    "user": os.environ["POSTGRES_USER"],
    "password": os.environ["POSTGRES_PASSWORD"],
    "connect_timeout": 5,
}

without_client_certificate = dict(
    base,
    sslmode="verify-full",
    sslrootcert="/run/secrets/postgres-mtls/ca.crt",
)
try:
    with psycopg.connect(**without_client_certificate) as connection:
        connection.execute("SELECT 1")
except psycopg.OperationalError:
    print("Connexion avec TLS mais sans certificat client : refusée (attendu).")
else:
    raise SystemExit("Échec : PostgreSQL a accepté une connexion sans certificat client.")

without_tls = dict(base, sslmode="disable")
try:
    with psycopg.connect(**without_tls) as connection:
        connection.execute("SELECT 1")
except psycopg.OperationalError:
    print("Connexion sans TLS : refusée (attendu).")
else:
    raise SystemExit("Échec : PostgreSQL a accepté une connexion sans TLS.")
PY
