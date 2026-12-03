#!/usr/bin/env bash
# Rehace la BD local pegote_dev desde cero con los módulos Pegote y usuarios de prueba.
# Usuarios: admin/admin · agente/agente (Pegote / Agente) · gestor/gestor (Pegote / Administrador)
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

docker compose run --rm -T odoo shell -c /etc/odoo/odoo.conf -d "$DB" --no-http <<'PY'
Users = env["res.users"].with_context(no_reset_password=True)
for login, name, group in [
    ("agente", "Agente de prueba", "pegote_art.group_pegote_agent"),
    ("gestor", "Administrador de prueba", "pegote_art.group_pegote_admin"),
]:
    Users.create({
        "login": login, "password": login, "name": name,
        "lang": "es_ES", "tz": "Europe/Madrid",
        "group_ids": [(6, 0, [env.ref("base.group_user").id, env.ref(group).id])],
    })
env.cr.commit()
PY

docker compose up -d odoo >/dev/null
echo "✅ $DB listo en http://localhost:8069"
