#!/usr/bin/env bash
# Prueba que una copia cifrada se puede restaurar (P0.4), sin tocar la base del entorno:
# la descifra, la carga en una base temporal, cuenta registros y archivos, y lo borra todo.
# La clave privada llega por la entrada estándar y no se guarda en el servidor. Desde el Mac:
#   ssh pegote /srv/pegote/staging/app/scripts/server_restore_check.sh staging [copia.tar.age] \
#     < ~/.config/pegote/backup-age.key
# Sin copia, usa la diaria más reciente.
set -euo pipefail

main() {
  # shellcheck source=scripts/server_env.sh
  source "$(dirname "$0")/server_env.sh" "${1:-}"
  local file="${2:-}"
  CHECK_DB="pegote_restore_check"
  [ -n "$file" ] || file="$(ls -1t "$BASE"/backups/daily/*.tar.age | head -1)"
  [ -f "$file" ] || fail "No existe la copia $file"

  TMP="$(mktemp -d)"
  trap 'rm -rf "$TMP"; docker compose exec -T db dropdb -U odoo --if-exists --force "$CHECK_DB" >/dev/null 2>&1 || true' EXIT
  age -d -i /dev/stdin "$file" | tar -xf - -C "$TMP"
  echo "• Descifrada: $(basename "$file")"

  docker compose exec -T db dropdb -U odoo --if-exists --force "$CHECK_DB"
  docker compose exec -T db createdb -U odoo "$CHECK_DB"
  docker compose exec -T db pg_restore -U odoo -d "$CHECK_DB" --no-owner <"$TMP/$DB.dump"

  local sql="select (select count(*) from sale_order), (select count(*) from res_partner),
    (select count(*) from ir_attachment where store_fname is not null)"
  echo "• Copia   (pedidos, contactos, archivos): $(docker compose exec -T db psql -U odoo -d "$CHECK_DB" -tA -F ' ' -c "$sql")"
  echo "• Entorno (pedidos, contactos, archivos): $(docker compose exec -T db psql -U odoo -d "$DB" -tA -F ' ' -c "$sql")"
  echo "• Ficheros en la copia: $(find "$TMP/$DB" -type f | wc -l) · .env y odoo.conf: $(ls "$TMP/env" "$TMP/odoo.conf" | wc -l)/2"
  echo "✅ La copia se restaura. Base temporal y ficheros borrados"
}

fail() {
  echo "❌ $*" >&2
  exit 1
}

main "$@"
exit
