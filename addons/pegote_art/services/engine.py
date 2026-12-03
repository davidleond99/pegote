"""Única redacción del asistente (P3.2).

El simulador y, más adelante, Instagram llaman a ``reply`` y a ninguna otra
función para escribirle al cliente. El precio, la capacidad y el estado del
pedido no salen de aquí: los calcula el código (P3.3 conecta las herramientas
y el modelo de IA). Hasta entonces la respuesta no afirma cifras ni fechas.
"""

# Lo que diría el asistente hoy. P3.3 sustituye el cuerpo, no la firma.
PENDING_REPLY = (
    "He leído tu mensaje. El precio y la semana te los confirmo en cuanto pueda "
    "decirte los de verdad, sin inventármelos."
)


def reply(conversation):
    """Texto del asistente para la conversación, sea del simulador o de Instagram."""
    conversation.ensure_one()
    return PENDING_REPLY
