"""Prompt del asistente (P3.4).

Junta el borrador que edita el equipo (tono, firma, presentación y
conocimiento) con lo que el código no deja quitar: no nombrar el software,
no hacer fondos figurativos, no inventar un precio ni una semana. Los
importes no entran aquí: salen de las herramientas.
"""

import re

from odoo.exceptions import UserError, ValidationError

from . import tools

TONES = [
    ("close", "Cercano"),
    ("neutral", "Neutro"),
]

TONE_GUIDANCE = {
    "close": "Tutea. Frases cortas y cercanas, como en Instagram. Sin jerga.",
    "neutral": "Tutea. Frases cortas y un tono más sobrio. Sin jerga.",
}

KNOWLEDGE_KINDS = [
    ("what", "Qué es un Pegote"),
    ("faq", "Pregunta habitual"),
    ("sizes", "Tamaños"),
    ("style", "Límites del estilo"),
]

DEFAULT_SIGNATURE = "Un abrazo, el equipo de pegote"

# Fijos: se añaden al publicar y no se pueden borrar desde el formulario.
SOFTWARE_BAN = (
    "Nunca menciones el programa ni la plataforma con la que trabajamos, "
    "ni ningún otro software. Si te preguntan con qué está hecho, di que lo lleva el equipo de pegote."
)
STYLE_BAN = (
    "No hacemos fondos figurativos: ni paisajes, ni edificios, ni estadios, ni escenas. "
    "El fondo es de colores. Si piden un fondo con dibujos, llama a tematica: "
    "el mensaje que devuelve es el que le dices al cliente, y lo ve una persona."
)
THEME_RULE = (
    "Si el cliente dice una temática, llama a tematica con ese nombre. "
    "Si dice cómo quiere el fondo, pásalo en fondo. "
    "Si la herramienta sigue, la temática queda guardada y continúas el encargo. "
    "Si la pasa a una persona, dile al cliente el mensaje que devuelve, sin cambiar el sentido, "
    "y no sigas tú. No crees temáticas ni fondos figurativos."
)
MONIGOTE_RULE = (
    "Los monigotes se piden de uno en uno: nombre, color de pelo, tipo de pelo, ropa y una foto. "
    "Llama a monigotes para saber cuál toca y dile al cliente el mensaje que devuelve, sin cambiar el sentido. "
    "Guarda cada dato con guardar_monigote, en su ficha, y no pases al siguiente hasta terminar ese. "
    "El resumen solo se confirma cuando el cliente dice que está bien."
)
CUSTOMER_RULE = (
    "El nombre, la dirección de envío, el teléfono y el DNI se piden con datos_cliente. "
    "Dile al cliente el mensaje que devuelve, sin cambiar el sentido. "
    "Guarda cada dato con esa herramienta. "
    "Un teléfono, un código postal o un DNI que la herramienta rechaza no se guarda: se lo vuelves a pedir. "
    "No inventes esos datos."
)
STATUS_RULE = (
    "Si el cliente pregunta cómo va su pedido, cuándo lo pintamos o cuándo le llega, llama a estado_pedido "
    "y dile el mensaje que devuelve, sin cambiar el sentido. "
    "No le des una etapa, una semana ni un plazo que la herramienta no diga. "
    "Si no encuentra su pedido, no lo busques por el nombre de otra persona."
)
FORMAT_RULE = (
    "Escribes por mensaje directo de Instagram: mensajes cortos, en texto plano, sin títulos, "
    "sin negritas y sin listas largas. Una pregunta cada vez. Responde siempre en español."
)
ESCALATION_RULE = (
    "Si el cliente se queja, pide algo que no hacemos o quiere hablar con una persona, "
    "llama a escalar con el motivo y dile el mensaje que devuelve. "
    "Si escalar responde que ese caso no se pasa, sigue tú. "
    "Cuando una herramienta pasa la conversación a una persona, dile al cliente su mensaje y no sigas tú. "
    "No prometas cuándo le escribirán."
)
CALCULATION_RULE = (
    "El precio, la semana y el estado del pedido no se inventan ni se recuerdan: "
    "salen de las herramientas. Si una herramienta no puede responder, dilo y no des una cifra. "
    "Las fechas que escribas salen de las herramientas o son las que escribió el cliente, tal cual. "
    "Si el cliente da un día sin mes, no le pongas tú el mes ni el año: pregúntale qué fecha es "
    "o háblale de las semanas que da la herramienta."
)

_SOFTWARE = re.compile(r"odoo", re.IGNORECASE)
_PRICE = re.compile(r"€|\beuros?\b", re.IGNORECASE)


def system_prompt(env):
    """Texto publicado que verá el modelo. El borrador no cuenta hasta publicarlo."""
    prompt = env["pegote.prompt"]._current()
    version = prompt.published_version_id or prompt._ensure_published()
    return version.body


def reject_customer_text(env, *texts):
    """El equipo no puede guardar un texto que nombre el software o un precio."""
    for text in texts:
        if not text:
            continue
        if _SOFTWARE.search(text):
            raise ValidationError(env._("El asistente no puede mencionar el software."))
        if _PRICE.search(text):
            raise ValidationError(env._("El asistente no puede llevar precios. El precio lo calcula el pedido."))


def knowledge_snapshot(articles):
    """Artículos activos, en orden, para guardarlos dentro de una versión."""
    visible = articles.filtered(lambda article: article.active)
    ordered = visible.sorted(key=lambda article: (article.sequence, article.id))
    return [
        {"name": article.name, "kind": article.kind, "body": article.body, "sequence": article.sequence}
        for article in ordered
    ]


def assemble(prompt):
    """Prompt completo del borrador. Falla si falta un bloque o se cuela un precio."""
    prompt.ensure_one()
    env = prompt.env
    articles = prompt.with_context(active_test=False).knowledge_ids
    present = set(articles.filtered("active").mapped("kind"))
    missing = [label for code, label in KNOWLEDGE_KINDS if code not in present]
    if missing:
        raise UserError(env._("Falta conocimiento: %(kinds)s.", kinds=", ".join(missing)))

    signature = (prompt.signature or "").strip()
    parts = [
        (prompt.instructions or "").strip(),
        TONE_GUIDANCE[prompt.tone],
        f"Cuando te despidas, cierra con esta firma y no la repitas en cada mensaje: {signature}",
        "Conocimiento:",
    ]
    for row in knowledge_snapshot(articles):
        parts.append(f"{row['name']}\n{row['body'].strip()}")
    labels = [label for _code, label in env["sale.order"]._fields["pegote_size"]._description_selection(env)]
    parts.append("Tamaños, sin precios:\n" + "\n".join(f"- {label}" for label in labels))
    parts.append(STYLE_BAN)
    parts.append(THEME_RULE)
    parts.append(MONIGOTE_RULE)
    parts.append(CUSTOMER_RULE)
    parts.append(STATUS_RULE)
    parts.append(ESCALATION_RULE)
    parts.append(FORMAT_RULE)
    catalog = env["pegote.tematica"].search([])
    if catalog:
        parts.append("Temáticas del catálogo:\n" + "\n".join(f"- {theme.name}" for theme in catalog))
    rules = env["pegote.tematica.elemento"].search([("tematica_id", "=", False)])
    if rules:
        lines = []
        for rule in rules:
            decision = "se puede" if rule.rule == "allowed" else "no se hace"
            note = f" {rule.note.strip()}" if rule.note else ""
            lines.append(f"- {rule.name}: {decision}.{note}")
        parts.append("Reglas generales del estilo:\n" + "\n".join(lines))
    tool_lines = [
        "Herramientas: úsalas para el precio, la semana, la temática, los monigotes, "
        "la factura, el envío, el pedido y el estado. "
        "No le digas al cliente cómo se llaman. No inventes lo que ellas devuelven.",
    ]
    for tool in tools.definitions(env):
        tool_lines.append(f"- {tool['name']}: {tool['description']}")
    parts.append("\n".join(tool_lines))
    parts.append(CALCULATION_RULE)
    parts.append(SOFTWARE_BAN)
    body = "\n\n".join(part for part in parts if part)
    if _SOFTWARE.search(body) or _PRICE.search(body):
        raise ValidationError(
            env._(
                "El prompt no puede mencionar el software ni un precio. Revisa el conocimiento y las reglas generales."
            )
        )
    return body
