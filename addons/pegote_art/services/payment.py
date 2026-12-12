"""Cobro con tarjeta (H2): qué se le dice al cliente y qué cuenta como reembolso total.

El cobro en sí es el de Odoo con Stripe (``payment_stripe``). Aquí solo hay
decisiones y textos fijos: el modelo de IA no redacta la confirmación de un pago.
"""

CONFIRMED_TEXT = (
    "%(greeting)s Hemos recibido el pago y tu cuadro está confirmado. "
    "Lo pintamos la semana %(week)s y te escribimos cuando salga del taller."
)
CONFIRMED_NO_WEEK_TEXT = (
    "%(greeting)s Hemos recibido el pago y tu cuadro está confirmado. Te escribimos cuando salga del taller."
)
CONFLICT_TEXT = (
    "%(greeting)s Hemos recibido el pago. La semana que elegiste se ha llenado "
    "mientras tanto: una persona del equipo te escribe por aquí para darte otra."
)

# Operaciones de una transacción que son un cobro al cliente (no un reembolso ni una validación).
PAYMENT_OPERATIONS = ("online_redirect", "online_direct", "online_token", "offline")


def first_name(partner):
    """Nombre de pila para el saludo; si no hay nombre, nada."""
    return (partner.name or "").strip().split(" ")[0]


def confirmation_text(order):
    """Mensaje al cliente cuando su pago confirma el pedido (P2.3)."""
    env = order.env
    name = first_name(order.partner_id)
    greeting = env._("¡Gracias, %(name)s!", name=name) if name else env._("¡Gracias!")
    if order.pegote_week_conflict:
        return env._(CONFLICT_TEXT, greeting=greeting)
    if order.semana_id:
        return env._(CONFIRMED_TEXT, greeting=greeting, week=order._get_pegote_week_range())
    return env._(CONFIRMED_NO_WEEK_TEXT, greeting=greeting)


def is_payment(tx):
    return tx.operation in PAYMENT_OPERATIONS


def refunded_amount(source_tx):
    """Lo devuelto de un cobro: suma de sus reembolsos hechos (en positivo)."""
    refunds = source_tx.child_transaction_ids.filtered(
        lambda child: child.operation == "refund" and child.state == "done"
    )
    return -sum(refunds.mapped("amount"))


def is_full_refund(source_tx):
    """¿Se ha devuelto todo lo cobrado? Se compara en la moneda del cobro."""
    currency = source_tx.currency_id
    return currency.compare_amounts(refunded_amount(source_tx), source_tx.amount) >= 0
