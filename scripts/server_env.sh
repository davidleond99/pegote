#!/usr/bin/env bash
# Variables comunes de un entorno del servidor. Lo cargan server_init.sh, server_nginx.sh y deploy.sh:
#   source scripts/server_env.sh <entorno>
# Deja Docker Compose apuntando a deploy/docker-compose.yml con el .env del entorno, de modo que
# `docker compose …` y scripts/modules.sh funcionan igual que en local.

case "${1:-}" in
  staging)
    HTTP_PORT=8069
    WS_PORT=8072
    ;;
  prod)
    HTTP_PORT=8169
    WS_PORT=8172
    ;;
  *)
    echo "Entorno desconocido: '${1:-}'. Usa staging o prod." >&2
    exit 2
    ;;
esac

PEGOTE_ENV="$1"
BASE="/srv/pegote/$PEGOTE_ENV"
APP="$BASE/app"
DB="pegote_$PEGOTE_ENV"

export COMPOSE_FILE="$APP/deploy/docker-compose.yml"
export COMPOSE_PROJECT_NAME="pegote-$PEGOTE_ENV"
export COMPOSE_ENV_FILES="$BASE/.env"
export PEGOTE_ENV BASE APP DB HTTP_PORT WS_PORT
