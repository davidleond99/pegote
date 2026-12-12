#!/usr/bin/env bash
# Copia diaria cifrada de un entorno del servidor (P0.4): base (pg_dump) + archivos (filestore)
# + .env y odoo.conf, en un solo fichero .tar.age.
# Uso (en el servidor, como root):
#   /srv/pegote/<entorno>/app/scripts/server_backup.sh <entorno>             copia ahora
#   /srv/pegote/<entorno>/app/scripts/server_backup.sh <entorno> --install   activa la copia diaria (03:30)
# Se cifra con la clave pública /srv/pegote/backup-age.pub: la privada solo la tiene David, así
# que una copia robada (aquí o fuera del servidor) no se puede leer.
# Guarda 7 diarias, 4 semanales (domingo) y 3 mensuales (día 1). Si existe el remoto de rclone
# «pegote-offsite», además la sube fuera del servidor.
set -euo pipefail

PUB=/srv/pegote/backup-age.pub
OFFSITE=pegote-offsite

main() {
  # shellcheck source=scripts/server_env.sh
  source "$(dirname "$0")/server_env.sh" "${1:-}"
  [ -s "$PUB" ] || fail "Falta la clave pública $PUB"
  if [ "${2:-}" = --install ]; then
    install_timer
    return
  fi

  local dir="$BASE/backups" stamp name filestore
  stamp="$(date +%Y%m%d-%H%M)"
  name="$DB-$stamp.tar.age"
  install -d -m 700 "$dir/daily" "$dir/weekly" "$dir/monthly"
  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"' EXIT

  docker compose exec -T db pg_dump -Fc -U odoo "$DB" >"$TMP/$DB.dump"
  cp "$BASE/.env" "$TMP/env"
  cp "$BASE/odoo.conf" "$TMP/odoo.conf"
  filestore="$(docker volume inspect -f '{{.Mountpoint}}' "${COMPOSE_PROJECT_NAME}_odoo-data")/filestore"

  umask 077
  tar -cf - -C "$TMP" "$DB.dump" env odoo.conf -C "$filestore" "$DB" | age -R "$PUB" >"$dir/daily/$name.part"
  mv "$dir/daily/$name.part" "$dir/daily/$name"

  [ "$(date +%u)" = 7 ] && cp "$dir/daily/$name" "$dir/weekly/"
  [ "$(date +%d)" = 01 ] && cp "$dir/daily/$name" "$dir/monthly/"
  keep "$dir/daily" 7
  keep "$dir/weekly" 4
  keep "$dir/monthly" 3
  echo "✅ Copia $name ($(du -h "$dir/daily/$name" | cut -f1))"

  if command -v rclone >/dev/null && rclone listremotes 2>/dev/null | grep -qx "$OFFSITE:"; then
    rclone copy "$dir" "$OFFSITE:pegote-backups/$PEGOTE_ENV" --include "{daily,weekly,monthly}/*.tar.age"
    echo "✅ Subida fuera del servidor ($OFFSITE)"
  else
    echo "⚠️  Sin remoto «$OFFSITE»: la copia solo está en este servidor"
  fi
}

keep() {
  ls -1t "$1"/*.tar.age 2>/dev/null | tail -n +"$(($2 + 1))" | xargs -r rm -f || true
}

install_timer() {
  cat >/etc/systemd/system/pegote-backup@.service <<'EOF'
[Unit]
Description=Copia cifrada de Pegote (%i)
After=docker.service
Requires=docker.service

[Service]
Type=oneshot
ExecStart=/srv/pegote/%i/app/scripts/server_backup.sh %i
Nice=10
IOSchedulingClass=idle
EOF
  cat >/etc/systemd/system/pegote-backup@.timer <<'EOF'
[Unit]
Description=Copia diaria cifrada de Pegote (%i)

[Timer]
OnCalendar=*-*-* 03:30:00
RandomizedDelaySec=10m
Persistent=true

[Install]
WantedBy=timers.target
EOF
  systemctl daemon-reload
  systemctl enable --now "pegote-backup@$PEGOTE_ENV.timer" >/dev/null
  echo "✅ Copia diaria activada: $(systemctl list-timers "pegote-backup@$PEGOTE_ENV.timer" --no-legend | awk '{print $1, $2, $3}')"
}

fail() {
  echo "❌ $*" >&2
  exit 1
}

main "$@"
exit
