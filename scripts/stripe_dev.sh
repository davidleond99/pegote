#!/usr/bin/env bash
# Stripe en local (P2.1–P2.6): aplica las claves de pruebas de .env al proveedor de la BD.
# Webhooks en local: en otra terminal, `stripe listen --api-key "$STRIPE_SECRET_KEY"
#   --forward-to localhost:8069/payment/stripe/webhook`; pon el whsec_ que imprime en
#   STRIPE_WEBHOOK_SECRET de .env y vuelve a ejecutar este script.
# Uso: scripts/stripe_dev.sh [bd]   (por defecto pegote_dev)
set -euo pipefail
cd "$(dirname "$0")/.."

DB="${1:-pegote_dev}"
docker compose run --rm -T odoo shell -c /etc/odoo/odoo.conf -d "$DB" --no-http --log-level=warn <<'PY'
from odoo.addons.pegote_art.services import stripe_setup
keys = stripe_setup.keys_from_env()
if stripe_setup.configure(env):
    env.cr.commit()
    print("✅ Stripe en modo de pruebas" + (" con webhook" if keys["webhook"] else " (sin webhook)"))
else:
    print("❌ Stripe no se activa: faltan claves de pruebas (STRIPE_SECRET_KEY y STRIPE_PUBLISHABLE_KEY)")
PY
docker compose restart odoo >/dev/null
