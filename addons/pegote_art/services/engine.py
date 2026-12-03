"""Única redacción del asistente (P3.2).

El simulador y, más adelante, Instagram llaman a ``reply`` y a ninguna otra
función para escribirle al cliente. El precio, la capacidad y el estado salen
de ``services/tools.py`` (P3.3). Esta función sigue sin citarlos: quién llama
a cada herramienta, y con qué palabras se lo dice al cliente, es el prompt (P3.4).
"""

# Lo que diría el asistente mientras el modelo no llama a las herramientas.
PENDING_REPLY = (
    "He leído tu mensaje. El precio y la semana te los confirmo en cuanto pueda "
    "decirte los de verdad, sin inventármelos."
)


def reply(conversation):
    """Texto del asistente para la conversación, sea del simulador o de Instagram."""
    conversation.ensure_one()
    return PENDING_REPLY
