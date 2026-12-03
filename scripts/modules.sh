#!/usr/bin/env bash
# Comprueba que una BD solo tiene los módulos de Pegote y sus dependencias (scripts/modules.py).
# Uso: scripts/modules.sh check|prune [bd]   (bd por defecto: pegote_dev)
#   check → sale con error y lista lo que sobra
#   prune → desinstala lo que sobra y vuelve a comprobar
set -euo pipefail
cd "$(dirname "$0")/.."

MODE="${1:-check}"
DB="${2:-pegote_dev}"
case "$MODE" in check | prune) ;; *) echo "Uso: $0 check|prune [bd]" >&2; exit 2 ;; esac

run() {
  docker compose run --rm -T -e PEGOTE_MODULES_MODE="$1" odoo \
    shell -c /etc/odoo/odoo.conf -d "$DB" --no-http --log-level=warn <scripts/modules.py
}

if [ "$MODE" = prune ]; then
  run prune | grep '^PEGOTE_' || true
fi

out="$(run check)"
extra="$(sed -n 's/^PEGOTE_EXTRA_MODULES: *//p' <<<"$out")"
count="$(sed -n 's/^PEGOTE_INSTALLED_COUNT: *//p' <<<"$out")"
if [ -z "$count" ]; then
  echo "❌ No se pudo leer la lista de módulos de $DB" >&2
  echo "$out" >&2
  exit 1
fi
if [ -n "$extra" ]; then
  echo "❌ $DB tiene módulos que Pegote no usa: $extra" >&2
  echo "   Desinstálalos con: scripts/modules.sh prune $DB" >&2
  echo "   Si alguno hace falta, añádelo a EXTRAS en scripts/modules.py con su motivo." >&2
  exit 1
fi
echo "✅ $DB: $count módulos, todos de Pegote o sus dependencias"
