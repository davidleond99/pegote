#!/usr/bin/env bash
# Prepara un entorno en el servidor la primera vez. Se puede repetir: no pisa nada que ya exista.
# Uso (en el servidor, como root):
#   git clone /srv/pegote/repo.git /srv/pegote/<entorno>/app
#   /srv/pegote/<entorno>/app/scripts/server_init.sh <entorno> <dominio>
# Crea .env y odoo.conf con secretos aleatorios, la imagen, la base pegote_<entorno> con los
# módulos de Pegote y el usuario admin (único: Odoo Enterprise cobra por usuario interno). Su contraseña
# se guarda en /srv/pegote/<entorno>/credenciales.txt (solo root).
set -euo pipefail

main() {
  local domain="${2:?Uso: server_init.sh <entorno> <dominio>}"
  # shellcheck source=scripts/server_env.sh
  source "$(dirname "$0")/server_env.sh" "${1:-}"
  cd "$APP"

  install -d -m 700 "$BASE" "$BASE/backups"

  if [ ! -f "$BASE/.env" ]; then
    sed -e "s/__ENTORNO__/$PEGOTE_ENV/" -e "s/__HTTP_PORT__/$HTTP_PORT/" -e "s/__WS_PORT__/$WS_PORT/" \
      -e "s/__POSTGRES_PASSWORD__/$(secret)/" deploy/env.example >"$BASE/.env"
    chmod 600 "$BASE/.env"
    echo "• Creado $BASE/.env"
  fi
  if [ ! -f "$BASE/odoo.conf" ]; then
    # 644: lo lee el usuario odoo del contenedor; $BASE (700) lo protege en el servidor.
    sed -e "s/__ENTORNO__/$PEGOTE_ENV/g" -e "s/__ADMIN_PASSWD__/$(secret)/" \
      deploy/odoo.conf.example >"$BASE/odoo.conf"
    chmod 644 "$BASE/odoo.conf"
    echo "• Creado $BASE/odoo.conf"
  fi

  docker compose build -q odoo
  docker compose up -d --wait db

  if docker compose exec -T db psql -U odoo -d postgres -tAc \
    "SELECT 1 FROM pg_database WHERE datname = '$DB'" | grep -q 1; then
    echo "• La base $DB ya existe: no se toca"
  else
    create_database "$domain"
  fi

  docker compose up -d odoo
  echo "✅ $PEGOTE_ENV en marcha en 127.0.0.1:$HTTP_PORT (falta Nginx: scripts/server_nginx.sh)"
}

secret() {
  openssl rand -base64 33 | tr -d '/+=\n' | cut -c1-32
}

create_database() {
  local domain="$1" admin
  admin="$(secret)"

  docker compose run --rm -T odoo -c /etc/odoo/odoo.conf -d "$DB" --no-http \
    -i pegote_art,pegote_brand --stop-after-init --log-level=warn
  # Fuera lo que entra solo por auto_install y Pegote no usa (scripts/modules.py).
  scripts/modules.sh prune "$DB"

  docker compose run --rm -T \
    -e PEGOTE_DOMAIN="$domain" -e PEGOTE_ADMIN="$admin" \
    odoo shell -c /etc/odoo/odoo.conf -d "$DB" --no-http --log-level=warn <<'PY'
import os

ICP = env["ir.config_parameter"].sudo()
ICP.set_param("web.base.url", "https://" + os.environ["PEGOTE_DOMAIN"])
ICP.set_param("web.base.url.freeze", "True")

env.ref("base.user_admin").write({"password": os.environ["PEGOTE_ADMIN"]})
env.cr.commit()
PY

  umask 077
  cat >"$BASE/credenciales.txt" <<EOF
$PEGOTE_ENV · https://$domain/equipo
admin $admin
EOF
  echo "• Base $DB creada. Usuario y contraseña en $BASE/credenciales.txt"
}

main "$@"
exit
