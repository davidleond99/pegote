"""Única redacción del asistente (P3.2).

El simulador y, más adelante, Instagram llaman a ``reply`` y a ninguna otra
función para escribirle al cliente. El texto que verá el modelo es
``services.prompt.system_prompt`` (P3.4): conocimiento, tono, firma y las
herramientas, sin precios y sin nombrar el software. Esta función sigue sin
llamar al modelo y sin citar cifras. Si la temática existe, es nueva o el
fondo es figurativo lo decide la herramienta ``tematica`` (P3.5). Cada
monigote, con su foto y el resumen que confirma el cliente, lo lleva
``monigotes`` (P3.6). El nombre, la dirección de envío, el teléfono y el DNI
los guarda ``datos_cliente`` (P3.7). En qué punto está el pedido y qué viene
después lo dice ``estado_pedido`` (P3.8). Si el asistente está apagado o la
conversación la lleva una persona, no contesta (P3.9). Con la clave de la API
(``PEGOTE_CLAUDE_API_KEY``) contesta el modelo con las herramientas (P3.10);
sin ella, un texto fijo que no inventa nada.
"""

from . import escalation, llm

# Lo que dice el asistente cuando no hay clave de la API: no inventa nada.
PENDING_REPLY = (
    "He leído tu mensaje. El precio y la semana te los confirmo en cuanto pueda "
    "decirte los de verdad, sin inventármelos."
)


def reply(conversation):
    """Texto del asistente para la conversación, sea del simulador o de Instagram.

    Vacío si el asistente está en pausa (P3.9): apagado, o la conversación la
    lleva una persona. Entonces no se contesta nada.
    """
    return reply_with_trace(conversation).text


def reply_with_trace(conversation):
    """Igual que ``reply``, con las herramientas usadas (para la batería de conversaciones)."""
    conversation.ensure_one()
    if escalation.is_paused(conversation):
        return llm.Result(text="")
    if not llm.configured():
        return llm.Result(text=PENDING_REPLY)
    return llm.respond(conversation)
