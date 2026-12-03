#!/bin/sh
set -eu

: "${GF_SECURITY_ADMIN_PASSWORD:?GRAFANA_ADMIN_PASSWORD must be set in .env}"
exec /run.sh "$@"
