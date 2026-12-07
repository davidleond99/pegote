"""Fichas de monigote de una conversación (P3.6).

Cada personaje se completa por separado: nombre, pelo, ropa y al menos una
foto. Los accesorios y las notas son opcionales. Cuando no falta nada, el
resumen es un texto fijo que el cliente confirma. No calcula precios y no
llama al modelo.
"""

_ASK = {
    "card": "¿Cómo se llama el monigote %(n)s?",
    "name": "¿Cómo se llama el monigote %(n)s?",
    "hair_color": "¿De qué color es el pelo de %(name)s?",
    "hair_type": "¿Cómo es el pelo de %(name)s?",
    "clothing": "¿Qué ropa lleva %(name)s?",
    "photos": "¿Me pasas una foto de %(name)s?",
}


def complete(order):
    """True si hay una ficha por monigote y a ninguna le falta pelo, ropa o foto."""
    rows = portrait(order)
    return bool(rows) and all(not row["missing"] for row in rows)


def portrait(order):
    """Una fila por monigote previsto, en el orden de las fichas."""
    quantity = order.pegote_monigote_qty or 1
    cards = list(order.monigote_ids)
    rows = []
    for index in range(1, quantity + 1):
        monigote = cards[index - 1] if index <= len(cards) else order.env["pegote.monigote"]
        if not monigote:
            rows.append({"index": index, "monigote_id": None, "name": None, "missing": ["card"]})
            continue
        name = (monigote.name or "").strip() or None
        rows.append(
            {
                "index": index,
                "monigote_id": monigote.id,
                "name": name,
                "missing": _missing(monigote),
            }
        )
    return rows


def status(order):
    """Lo que se le puede decir al cliente ahora, y qué ficha sigue abierta."""
    order.ensure_one()
    rows = portrait(order)
    pending = next((row for row in rows if row["missing"]), None)
    confirmed = bool(order.pegote_monigotes_confirmed) and pending is None
    return {
        "complete": pending is None,
        "confirmed": confirmed,
        "next": _next(pending),
        "message": _message(order, pending, confirmed),
    }


def _missing(monigote):
    missing = []
    if not (monigote.name or "").strip():
        missing.append("name")
    if not (monigote.hair_color or "").strip():
        missing.append("hair_color")
    if not (monigote.hair_type or "").strip():
        missing.append("hair_type")
    if not (monigote.clothing or "").strip():
        missing.append("clothing")
    if not monigote.photo_ids:
        missing.append("photos")
    return missing


def _next(row):
    if not row:
        return None
    return {"index": row["index"], "monigote_id": row["monigote_id"], "missing": row["missing"][0]}


def _message(order, pending, confirmed):
    env = order.env
    if pending:
        name = pending["name"] or env._("el monigote %(n)s", n=pending["index"])
        return env._(_ASK[pending["missing"][0]], n=pending["index"], name=name)
    lines = []
    cards = list(order.monigote_ids)
    for row in portrait(order):
        lines.append(f"{row['index']}. {_describe(env, cards[row['index'] - 1])}")
    body = "\n".join(lines)
    if confirmed:
        return env._("Quedan confirmados así:\n\n%(body)s", body=body)
    return env._("Así quedan los monigotes:\n\n%(body)s\n\n¿Lo confirmas así?", body=body)


def _describe(env, monigote):
    parts = [f"{(monigote.name or '').strip()}."]
    hair = ", ".join(part for part in ((monigote.hair_color or "").strip(), (monigote.hair_type or "").strip()) if part)
    if hair:
        parts.append(env._("Pelo %(hair)s.", hair=hair))
    clothing = (monigote.clothing or "").strip()
    if clothing:
        parts.append(env._("Ropa: %(clothing)s.", clothing=clothing))
    accessories = (monigote.accessories or "").strip()
    if accessories:
        parts.append(env._("Accesorios: %(accessories)s.", accessories=accessories))
    notes = (monigote.notes or "").strip()
    if notes:
        parts.append(env._("Notas: %(notes)s.", notes=notes))
    photos = len(monigote.photo_ids)
    if photos == 1:
        parts.append(env._("1 foto."))
    elif photos:
        parts.append(env._("%(count)s fotos.", count=photos))
    return " ".join(parts)
