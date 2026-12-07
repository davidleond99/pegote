"""Estado del pedido para el cliente (P3.8).

Cuando el cliente pregunta cómo va su encargo, el asistente le dice en qué
etapa está y qué viene después. La etapa y la semana salen del pedido; aquí
solo se traducen a un texto fijo, el mismo que enseña el portal. No calcula
precios, no inventa fechas y no llama al modelo.
"""

# Qué viene después, según la etapa. La semana, si hay, la pone el pedido.
_NEXT_STEP = {
    "inquiry": "Cuando tenga el tamaño, la temática y los monigotes, te paso el presupuesto.",
    "quote": "Si te parece bien, el siguiente paso es el pago, que reserva tu semana.",
    "pending_payment": "",
    "confirmed": "Cuando lo terminemos, te avisamos del envío.",
    "production": "Cuando salga del taller, te avisamos del envío.",
    "shipped": "",
    "done": "Si quieres otro, cuéntame y empezamos uno nuevo.",
    "cancelled": "",
}
_WITHOUT_WEEK = {
    "pending_payment": "En cuanto se reciba el pago, reservamos tu semana.",
}
# Etapas en las que la frase del portal sobra: «Estamos pintando tu cuadro» ya dice cuándo.
_HEADLINE_ONLY = ("production",)
NO_ORDER = "Todavía no tengo ningún pedido tuyo. Si quieres, empezamos uno."


def find_order(conversation):
    """Pedido del que se habla: el de la conversación o, si no tiene, el del cliente.

    Del cliente se coge el que está en curso (el mismo que ve en el portal) y,
    si no hay ninguno, el último. Nunca se busca por nombre: sería enseñar el
    pedido de otra persona.
    """
    conversation.ensure_one()
    if conversation.order_id:
        return conversation.order_id
    sale_order = conversation.env["sale.order"]
    if not conversation.partner_id:
        return sale_order
    orders = sale_order.search(
        [("partner_id", "child_of", conversation.partner_id.commercial_partner_id.id)],
        order="date_order desc, id desc",
    )
    return sale_order._get_pegote_portal_summary(orders)["current"] or orders[:1]


def describe(order):
    """Texto para el cliente: dónde está su cuadro y qué viene después."""
    order.ensure_one()
    env = order.env
    stage = order.pegote_stage
    headline = order._get_pegote_portal_headline()
    detail = "" if stage in _HEADLINE_ONLY else headline["text"]
    if not detail and stage in _WITHOUT_WEEK:
        detail = env._(_WITHOUT_WEEK[stage])
    next_step = env._(_NEXT_STEP[stage]) if _NEXT_STEP[stage] else ""
    return " ".join(line for line in (f"{headline['title']}.", detail, next_step) if line)
