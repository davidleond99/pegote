#!/usr/bin/env bash
# Rehace la BD local pegote_dev desde cero con los módulos Pegote.
# Usuario: admin/admin (único: Odoo Enterprise cobra por usuario interno)
set -euo pipefail
cd "$(dirname "$0")/.."

DB=pegote_dev
docker compose up -d db >/dev/null
docker compose stop odoo >/dev/null 2>&1 || true
docker compose exec -T db dropdb -U "${POSTGRES_USER:-odoo}" --if-exists --force "$DB"

docker compose run --rm -T odoo -c /etc/odoo/odoo.conf -d "$DB" \
  -i pegote_art,pegote_brand --without-demo=all --stop-after-init

# Fuera lo que entra solo por auto_install y Pegote no usa (scripts/modules.py).
scripts/modules.sh prune "$DB"

docker compose up -d odoo >/dev/null
echo "✅ $DB listo en http://localhost:8069"
