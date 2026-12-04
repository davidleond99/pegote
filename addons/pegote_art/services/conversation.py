"""Máquina de estados de la conversación (P3.1).

Recorrido del cliente: información → disponibilidad → personalización →
presupuesto → pago → confirmación. El asistente pide el cambio; esto decide
si toca. No habla con el cliente, no calcula el precio y no reserva la semana:
mira lo que ya hay en el pedido (cotizador, capacidad, fichas, etapa).

Adelante solo un paso, y solo si no falta nada de esa fase. Atrás, a cualquier
fase anterior, hasta que se confirma: a partir de ahí la conversación no vuelve.
"""

from . import capacity, customer, monigotes

# Orden del recorrido. Las etiquetas viven en el pedido.
PHASES = (
    "information",
    "availability",
    "customization",
    "quote",
    "payment",
    "confirmation",
)

# Etapas en las que el encargo ya está aceptado (pagado o confirmado a mano).
CONFIRMED_STAGES = ("confirmed", "production", "shipped", "done")

# Códigos de lo que puede faltar para entrar en una fase. El pedido los traduce.
GAP_CODES = (
    "size",
    "theme",
    "week",
    "blocked",
    "room",
    "monigotes",
    "monigote_detail",
    "monigote_summary",
    "canvas_price",
    "frame_price",
    "price",
    "customer",
    "confirmed",
)


def phase_index(phase):
    return PHASES.index(phase)


def next_phase(phase):
    """La fase que sigue, o None si ya es la última."""
    index = phase_index(phase) + 1
    if index >= len(PHASES):
        return None
    return PHASES[index]


def can_move(current, target):
    """¿Se puede pasar de ``current`` a ``target``?

    El mismo sitio, un paso adelante o cualquier paso atrás. Confirmación es
    el final: no se sale de ella. Saltarse fases no se permite.
    """
    if current == "confirmation":
        return target == "confirmation"
    return phase_index(target) <= phase_index(current) + 1


def gaps(order, target):
    """Códigos de lo que falta para entrar en ``target``. Vacío si se puede.

    Cada fase incluye lo que pedían las anteriores. Quien llama solo debe
    consultarlo al avanzar: volver atrás no exige nada.
    """
    target_index = phase_index(target)
    if not target_index:
        return ()
    missing = []
    if target_index >= phase_index("availability"):
        if not order.pegote_size:
            missing.append("size")
        if not order.tematica_id:
            missing.append("theme")
    if target_index >= phase_index("customization"):
        missing.extend(_week_gaps(order))
    if target_index >= phase_index("quote"):
        missing.extend(_monigote_gaps(order))
    if target_index >= phase_index("payment"):
        missing.extend(_price_gaps(order))
        missing.extend(customer.gaps(order))
    if target_index >= phase_index("confirmation") and order.pegote_stage not in CONFIRMED_STAGES:
        missing.append("confirmed")
    return tuple(missing)


def _monigote_gaps(order):
    """Falta una ficha, le falta pelo ropa o foto, o el cliente no ha confirmado el resumen."""
    if len(order.monigote_ids) < (order.pegote_monigote_qty or 1):
        return ("monigotes",)
    if not monigotes.complete(order):
        return ("monigote_detail",)
    if not order.pegote_monigotes_confirmed:
        return ("monigote_summary",)
    return ()


def _week_gaps(order):
    week = order.semana_id
    if not week:
        return ("week",)
    if week.blocked:
        return ("blocked",)
    # El propio pedido no se cuenta: su reserva o su hueco ya confirmado siguen siendo suyos.
    if not capacity.has_room(week, exclude_orders=order):
        return ("room",)
    return ()


def _price_gaps(order):
    if not order.pegote_size:
        return ()
    quote = order._pegote_get_quote()
    if quote.priced:
        return ()
    missing = []
    if order.pegote_size == "custom":
        if not order.pegote_custom_price:
            missing.append("canvas_price")
        if order.pegote_frame and not order.pegote_custom_frame_price:
            missing.append("frame_price")
    if not missing:
        missing.append("price")
    return tuple(missing)
