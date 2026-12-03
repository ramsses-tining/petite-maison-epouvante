#!/bin/sh
set -eu

: "${POSTGRES_EXPORTER_PASSWORD:?POSTGRES_EXPORTER_PASSWORD must be set in .env}"
export PGPASSWORD="${POSTGRES_PASSWORD:?POSTGRES_PASSWORD must be set in .env}"

exec psql \
  -v ON_ERROR_STOP=1 \
  -v exporter_password="${POSTGRES_EXPORTER_PASSWORD}" \
  -h db \
  -U "${POSTGRES_USER}" \
  -d "${POSTGRES_DB}" \
  -f /scripts/create-exporter-role.sql
