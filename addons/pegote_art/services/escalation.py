"""Escalado y pausa del asistente (P3.9).

Qué casos pasan a una persona y cuándo el asistente se calla. Los casos de
la maqueta 3c («Te pasa la conversación cuando…») se encienden y se apagan
en el asistente; los fijos pasan siempre. Una conversación que lleva una
persona no la contesta el asistente hasta que se la devuelven. Si el
asistente está apagado, no contesta ninguna.

No habla con el cliente: el texto fijo es el que el asistente le dice.
"""

# Casos que el administrador enciende o apaga (maqueta 3c), con su campo en el asistente.
CASES = [
    ("payment", "Falla un pago"),
    ("new_theme", "Piden temática nueva"),
    ("custom_size", "Medida especial"),
    ("complaint", "Hay una queja"),
    ("full_week", "Semana llena"),
]
CASE_FIELDS = {code: f"handoff_{code}" for code, _label in CASES}

# Casos que pasan siempre: lo que no hacemos y quien pide hablar con una persona.
ALWAYS = [
    ("figurative", "Fondo figurativo"),
    ("out_of_scope", "Fuera de alcance"),
    ("person", "Pide hablar con una persona"),
    # Casos que el equipo escribe en el conocimiento («Pásala también cuando…»).
    ("knowledge", "Lo dice el conocimiento"),
    ("assistant_error", "El asistente no pudo responder"),
    # Los pasa el filtro de mensajes (``services.guard``) al tercer intento.
    ("manipulation", "Intenta manipular al asistente"),
    ("abuse", "Insultos o contenido dañino"),
]

# Motivos que el asistente puede dar al llamar a ``escalar``. Los demás los detecta el código.
TOOL_REASONS = ("complaint", "out_of_scope", "person", "knowledge")

HANDOFF_MESSAGE = "Se lo paso a una persona del equipo, que te escribe por aquí en cuanto pueda."


def labels(env):
    """Código → texto de cada motivo, para la nota del aviso."""
    return {code: env._(label) for code, label in CASES + ALWAYS}


def enabled(env, code):
    """¿Este caso pasa a una persona? Los fijos, siempre; los de la maqueta, si están encendidos."""
    if code in dict(ALWAYS):
        return True
    if code not in CASE_FIELDS:
        raise ValueError(f"Motivo de escalado desconocido: {code}")
    return bool(env["pegote.prompt"]._current()[CASE_FIELDS[code]])


def is_paused(conversation):
    """El asistente no contesta: está apagado o la conversación ya la lleva una persona."""
    conversation.ensure_one()
    if conversation.handed_off:
        return True
    return not conversation.env["pegote.prompt"]._current().bot_active


def hand_off(conversation, code, detail=None):
    """Pasa la conversación a una persona si el caso está encendido. Devuelve si lo ha hecho.

    Deja el motivo en la conversación y el aviso «Tomar la conversación» en su
    pedido, si lo tiene. Si ya la lleva una persona, no duplica el aviso.
    """
    conversation.ensure_one()
    env = conversation.env
    if not enabled(env, code):
        return False
    label = labels(env)[code]
    reason = f"{label}: {detail}" if detail else label
    if not conversation.handed_off:
        conversation.write({"handed_off": True, "handoff_reason": reason})
    if conversation.order_id:
        conversation.order_id.pegote_hand_off(reason)
    return True


def payment_failed(order, detail=None):
    """Falla un pago (lo llamará el cobro, H2): pasa a una persona las conversaciones del pedido."""
    order.ensure_one()
    env = order.env
    if not enabled(env, "payment"):
        return False
    conversations = env["pegote.conversacion"].search([("order_id", "=", order.id)])
    if not conversations:
        order.pegote_hand_off(f"{labels(env)['payment']}: {detail}" if detail else labels(env)["payment"])
        return True
    for conversation in conversations:
        hand_off(conversation, "payment", detail)
    return True
