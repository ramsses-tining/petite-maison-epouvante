#!/bin/sh
set -eu

: "${GRAFANA_ADMIN_PASSWORD:?GRAFANA_ADMIN_PASSWORD must be set in .env}"
exec /run.sh "$@"
