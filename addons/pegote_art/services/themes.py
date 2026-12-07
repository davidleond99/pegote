"""Temática y fondo de una conversación (P3.5).

Mira el catálogo y las reglas de estilo. No crea temáticas, no redacta un
precio y no llama al modelo: dice si se puede seguir o si hay que explicarlo
y pasarlo a una persona. El texto para el cliente es fijo.
"""

import re
import unicodedata

# Palabras de las reglas que no dicen, por sí solas, que el fondo sea figurativo.
_STOP = frozenset(
    {
        "para",
        "como",
        "esta",
        "este",
        "esto",
        "sobre",
        "desde",
        "hasta",
        "donde",
        "cuando",
        "porque",
        "pero",
        "solo",
        "cada",
        "todo",
        "toda",
        "todos",
        "todas",
        "fondo",
        "fondos",
        "color",
        "colores",
        "siempre",
        "pueden",
        "puede",
        "elegir",
        "hacer",
        "hacemos",
        "hace",
        "hecho",
        "linea",
        "obras",
    }
)
_TOKEN = re.compile(r"[a-z0-9]+")
_MIN_WORD = 4

# Lo que se le dice al cliente. Quien llame a la herramienta lo repite; no lo cambia.
EXPLAIN_NEW = (
    "Esa temática todavía no la tenemos hecha. La anoto y se la paso a una persona del equipo, "
    "que te cuenta cómo la haríamos."
)
# Temática nueva con el caso «Piden temática nueva» apagado (P3.9): se explica y se sigue.
EXPLAIN_NEW_CATALOG = "Esa temática todavía no la tenemos hecha. Si quieres, te cuento las que ya hacemos y eliges una."
EXPLAIN_FIGURATIVE = (
    "El fondo no lo hacemos con dibujos: ni paisajes, ni edificios, ni estadios, ni escenas. "
    "Es de colores, y los puedes elegir. Se lo paso a una persona del equipo para confirmarlo."
)
EXPLAIN_BOTH = (
    "Esa temática todavía no la tenemos hecha, y el fondo no lo hacemos con dibujos: es de colores. "
    "Lo anoto y se lo paso a una persona del equipo."
)


def assess(env, name=None, background=None):
    """Qué hacer con una temática y, si viene, con el fondo que piden.

    ``continue``: está en el catálogo (o solo piden colores) y se sigue.
    ``new``: no está en el catálogo. ``figurative``: el fondo no se hace.
    ``both``: las dos cosas. En esos tres casos hay que explicarlo y escalar.
    """
    name = (name or "").strip()
    background = (background or "").strip()
    theme = _find_theme(env, name) if name else env["pegote.tematica"]
    figurative = _is_figurative(env, theme, None if theme else name, background)
    new = bool(name) and not theme
    if figurative and new:
        result = "both"
    elif figurative:
        result = "figurative"
    elif new:
        result = "new"
    else:
        result = "continue"
    return {
        "result": result,
        "escalate": result != "continue",
        "message": _message(env, result),
        "reason": _reason(env, result, name, background),
        "tematica_id": theme.id or None,
        "tematica": theme.name or None,
    }


def _find_theme(env, name):
    """Temática activa con ese nombre, sin distinguir mayúsculas ni tildes."""
    folded = _fold(name)
    if not folded:
        return env["pegote.tematica"]
    for theme in env["pegote.tematica"].search([]):
        if _fold(theme.name) == folded:
            return theme
    return env["pegote.tematica"]


def _is_figurative(env, theme, name, background):
    text = " ".join(part for part in (name, background) if part)
    if not text:
        return False
    return _mentions(text, _keywords(_forbidden(env, theme)))


def _forbidden(env, theme):
    """Reglas prohibidas generales y, si hay temática, las suyas."""
    general = env["pegote.tematica.elemento"].search([("rule", "=", "forbidden"), ("tematica_id", "=", False)])
    if not theme:
        return general
    return general | theme.element_ids.filtered(lambda element: element.rule == "forbidden")


def _keywords(elements):
    words = []
    for element in elements:
        words.extend(_tokens(element.name))
        words.extend(_tokens(element.note or ""))
    return words


def _mentions(text, keywords):
    for token in _tokens(text):
        for keyword in keywords:
            if token == keyword:
                return True
            short, long = (token, keyword) if len(token) <= len(keyword) else (keyword, token)
            if len(short) >= _MIN_WORD and long.startswith(short):
                return True
    return False


def _tokens(text):
    return [token for token in _TOKEN.findall(_fold(text)) if len(token) >= _MIN_WORD and token not in _STOP]


def _fold(text):
    normalized = unicodedata.normalize("NFKD", text or "")
    without_accents = "".join(char for char in normalized if not unicodedata.combining(char))
    return without_accents.casefold().strip()


def _message(env, result):
    text = {"new": EXPLAIN_NEW, "figurative": EXPLAIN_FIGURATIVE, "both": EXPLAIN_BOTH}.get(result)
    if not text:
        return None
    return env._(text)


def _reason(env, result, name, background):
    if result == "continue":
        return None
    parts = []
    if result in ("new", "both") and name:
        parts.append(env._("Temática nueva: %(name)s. No está en el catálogo.", name=name))
    if result in ("figurative", "both"):
        detail = background or name
        parts.append(env._("Fondo figurativo: %(detail)s.", detail=detail))
    return " ".join(parts)
