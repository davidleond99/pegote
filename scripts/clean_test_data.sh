#!/usr/bin/env bash
# Vacía los datos de prueba de una base de Pegote y deja la configuración.
#   En el servidor:  /srv/pegote/staging/app/scripts/clean_test_data.sh staging
#   En local:        scripts/clean_test_data.sh dev [bd]      (por defecto pegote_dev)
# Borra conversaciones (simulador e Instagram), avisos de Instagram, pedidos con sus monigotes
# y fotos, pagos, transacciones, facturas de cliente, tarjetas guardadas y los clientes que
# venían de ellos. El siguiente pedido vuelve a ser S00001.
# Se queda: usuarios, catálogo, precios, semanas, prompt y conocimiento, escenarios, Stripe y
# el resto de la configuración. Nunca en producción. En el servidor hace antes una copia.
set -euo pipefail

main() {
  local target="${1:-}" db dump
  case "$target" in
    staging)
      # shellcheck source=scripts/server_env.sh
      source "$(dirname "$0")/server_env.sh" staging
      cd "$APP"
      db="$DB"
      ;;
    dev)
      cd "$(dirname "$0")/.."
      db="${2:-pegote_dev}"
      ;;
    *)
      echo "Uso: clean_test_data.sh staging | dev [bd]. Producción no." >&2
      exit 2
      ;;
  esac
  case "$db" in
    pegote_prod*) fail "Producción no se vacía" ;;
    pegote_*) ;;
    *) fail "La base '$db' no es de Pegote" ;;
  esac

  if [ "${PEGOTE_CLEAN_YES:-}" != "$db" ]; then
    read -r -p "Se borran los pedidos, conversaciones y clientes de prueba de $db. Escribe $db para seguir: " answer
    [ "$answer" = "$db" ] || fail "Cancelado"
  fi

  if [ "$target" = staging ]; then
    dump="$BASE/backups/preclean-$(date +%Y%m%d-%H%M%S).dump"
    docker compose exec -T db pg_dump -Fc -U odoo "$db" >"$dump"
    echo "• Copia de la base: $dump"
  fi

  docker compose run --rm -T odoo shell -c /etc/odoo/odoo.conf -d "$db" --no-http --log-level=warn <<'PY'
ctx = dict(env.context, force_delete=True, tracking_disable=True, active_test=False)
env = env(context=ctx)
sudo = lambda model: env[model].sudo()  # noqa: E731

users = sudo("res.users").search([])
keep = users.partner_id | sudo("res.company").search([]).partner_id
orders = sudo("sale.order").search([])
conversations = sudo("pegote.conversacion").search([])
events = sudo("pegote.instagram.evento").search([])
customers = (
    orders.partner_id
    | orders.partner_invoice_id
    | orders.partner_shipping_id
    | conversations.partner_id
    | sudo("res.partner").search([("pegote_instagram_user_id", "!=", False)])
)
customers = sudo("res.partner").search([("id", "child_of", customers.ids)]) - keep

transactions = sudo("payment.transaction").search([])
payments = sudo("account.payment").search([]) | transactions.payment_id
moves = (
    sudo("account.move").search([("move_type", "in", ("out_invoice", "out_refund", "out_receipt"))])
    | payments.move_id
    | transactions.invoice_ids
    | orders.invoice_ids
)
summary = {
    "pedidos": len(orders),
    "conversaciones": len(conversations),
    "avisos de Instagram": len(events),
    "transacciones": len(transactions),
    "pagos": len(payments),
    "facturas y asientos": len(moves),
    "clientes": len(customers),
}

transactions.unlink()
payments.filtered(lambda payment: payment.state not in ("draft", "canceled")).action_draft()
moves.filtered(lambda move: move.state in ("posted", "cancel")).button_draft()
payments.unlink()
moves.exists().unlink()

orders.filtered(lambda order: order.state != "cancel").with_context(disable_cancel_warning=True)._action_cancel()
orders.unlink()
conversations.unlink()
sudo("ir.attachment").search([("res_model", "=", "pegote.instagram.evento")]).unlink()
events.unlink()

sudo("payment.token").search([("partner_id", "in", customers.ids)]).unlink()
archived = 0
for partner in customers.sorted("id", reverse=True):
    try:
        with env.cr.savepoint():
            partner.unlink()
    except Exception:  # noqa: BLE001 — si algo lo sigue usando, se archiva
        partner.active = False
        archived += 1

sudo("ir.sequence").search([("code", "=", "sale.order")]).write({"number_next": 1})
env.cr.commit()

left = {
    "pedidos": sudo("sale.order").search_count([]),
    "conversaciones": sudo("pegote.conversacion").search_count([]),
    "facturas de cliente": sudo("account.move").search_count([("move_type", "in", ("out_invoice", "out_refund"))]),
    "transacciones": sudo("payment.transaction").search_count([]),
}
print("Borrado:", ", ".join(f"{count} {name}" for name, count in summary.items()))
if archived:
    print(f"Clientes archivados (algo los sigue usando): {archived}")
print("Queda:", ", ".join(f"{count} {name}" for name, count in left.items()))
PY
  echo "✅ $db sin datos de prueba. El siguiente pedido será S00001."
}

fail() {
  echo "❌ $*" >&2
  exit 1
}

main "$@"
exit
