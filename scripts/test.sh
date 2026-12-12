#!/usr/bin/env bash
# Ejecuta los tests de los módulos Pegote en una BD efímera, limpia como staging y producción:
# instala, desinstala lo que Pegote no usa (scripts/modules.sh prune) y lanza los tests.
# Uso: scripts/test.sh [test-tags]   (por defecto: /pegote_art,/pegote_brand)
set -euo pipefail
cd "$(dirname "$0")/.."

TAGS="${1:-/pegote_art,/pegote_brand}"
# Sin claves de Stripe: los tests simulan la pasarela y no dependen de la cuenta (igual que en CI).
NO_STRIPE=(-e PEGOTE_STRIPE_SECRET_KEY= -e PEGOTE_STRIPE_PUBLISHABLE_KEY= -e PEGOTE_STRIPE_WEBHOOK_SECRET=)
DB="pegote_test_$(date +%s)"
LOG="$(mktemp -t pegote-test.XXXXXX)"

cleanup() {
  docker compose exec -T db dropdb -U "${POSTGRES_USER:-odoo}" --if-exists --force "$DB" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker compose up -d db >/dev/null
docker compose run --rm -T "${NO_STRIPE[@]}" odoo -c /etc/odoo/odoo.conf -d "$DB" \
  -i pegote_art,pegote_brand --stop-after-init --without-demo=all --log-level=warn
scripts/modules.sh prune "$DB"

set +e
docker compose run --rm -T "${NO_STRIPE[@]}" odoo \
  -c /etc/odoo/odoo.conf -d "$DB" \
  -u pegote_art,pegote_brand \
  --test-enable --test-tags "$TAGS" \
  --stop-after-init --without-demo=all --log-level=test 2>&1 | tee "$LOG"
status=${PIPESTATUS[0]}
set -e

# Odoo puede salir con 0 aunque haya tests fallidos: exigimos el resumen limpio
# y ninguna línea de log de nivel ERROR o CRITICAL.
if [ "$status" -ne 0 ] \
  || ! grep -Eq "odoo\.tests\.result: 0 failed, 0 error\(s\) of [1-9][0-9]* tests" "$LOG" \
  || grep -Eq "^[0-9-]+ [0-9:,]+ [0-9]+ (ERROR|CRITICAL) " "$LOG"; then
  echo "❌ Tests en rojo" >&2
  exit 1
fi
echo "✅ Tests en verde"
