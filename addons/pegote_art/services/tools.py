"""Herramientas del asistente (P3.3).

Las llama el modelo, no al revés: aquí no hay cliente de IA. Cada una devuelve
datos que ya calculan el cotizador, la capacidad o el pedido. No redactan la
respuesta y no inventan un precio, una semana ni un enlace de pago.

``crear_pago`` (H2) prepara el enlace de pago: pasa el pedido a «Pendiente de
pago», que reserva la semana, y devuelve el enlace del pedido, donde el cliente
paga con tarjeta. Si al pedido le falta algo, dice qué. El prompt publicado
(P3.4) dice cuándo llamarlas; ``reply()`` todavía no llama al modelo.
``tematica`` (P3.5) decide si se sigue o si se explica y se escala.
``monigotes`` (P3.6) pide cada personaje por separado y el resumen que confirma
el cliente. ``datos_cliente`` (P3.7) guarda el nombre, la dirección de envío,
el teléfono y el DNI, y rechaza los que no valen. ``estado_pedido`` (P3.8)
dice en qué etapa está el pedido y qué viene después. Qué casos pasan a una
persona lo decide ``services.escalation`` (P3.9): una queja, algo fuera de
alcance, una medida especial, una semana llena o una temática nueva.
"""

from odoo import fields
from odoo.exceptions import UserError

from . import capacity, customer, escalation, monigotes, pricing, status, themes

TOOL_NAMES = (
    "precio",
    "disponibilidad",
    "guardar_pedido",
    "tematica",
    "guardar_monigote",
    "monigotes",
    "datos_cliente",
    "crear_pago",
    "escalar",
    "estado_pedido",
)

# Semanas que se le pueden ofrecer de una vez. El resto se pide otra vez.
_MAX_WEEKS = 8
_MONIGOTE_FIELDS = ("name", "hair_color", "hair_type", "clothing", "accessories", "notes")
_ORDER_FIELDS = {"size", "monigotes", "frame", "tematica", "semana_id"}
# Etapas en las que se puede preparar un cobro. En «Pendiente de pago» con la semana aún
# reservada, el enlace ya está enviado y se devuelve el mismo.
_PAYABLE_STAGES = {"inquiry", "quote"}


class ToolError(Exception):
    """La herramienta no puede hacer lo que se le pide. El modelo lo explica; esto no."""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def definitions(env):
    """Contrato que verá el modelo: nombre, qué hace y qué argumentos admite."""
    sizes = env["sale.order"]._fields["pegote_size"].get_values(env)
    return [
        {
            "name": "precio",
            "description": "Precio de un Pegote según el catálogo. No lo guardes: solo consulta.",
            "parameters": {
                "size": {"type": "string", "enum": sizes},
                "monigotes": {"type": "integer"},
                "frame": {"type": "boolean"},
            },
            "required": ["size"],
        },
        {
            "name": "disponibilidad",
            "description": (
                "Próximas semanas con hueco, de la más cercana a la más lejana. "
                "Al cliente se le propone la primera (suggested_week_id); las demás, solo si no le va bien."
            ),
            "parameters": {"limit": {"type": "integer"}},
            "required": [],
        },
        {
            "name": "guardar_pedido",
            "description": (
                "Crea o actualiza el pedido de esta conversación. No inventa temáticas. "
                "Una medida especial o una semana sin hueco pueden pasar la conversación a una persona."
            ),
            "parameters": {
                "size": {"type": "string", "enum": sizes},
                "monigotes": {"type": "integer"},
                "frame": {"type": "boolean"},
                "tematica": {"type": "string"},
                "semana_id": {"type": "integer"},
            },
            "required": [],
        },
        {
            "name": "tematica",
            "description": (
                "Decide una temática o un fondo. Si está en el catálogo, la guarda y se sigue. "
                "En fondo van los colores y los detalles que pide el cliente para el cuadro; si se "
                "pueden hacer, quedan apuntados en el pedido. "
                "Si es nueva o el fondo es figurativo, explica y pasa la conversación a una persona. "
                "No crea temáticas."
            ),
            "parameters": {
                "name": {"type": "string"},
                "fondo": {"type": "string"},
            },
            "required": [],
        },
        {
            "name": "guardar_monigote",
            "description": (
                "Crea o actualiza la ficha de un monigote del pedido de esta conversación. "
                "photo_ids añade a la ficha fotos que mandó el cliente en esta conversación."
            ),
            "parameters": {
                "monigote_id": {"type": "integer"},
                "name": {"type": "string"},
                "hair_color": {"type": "string"},
                "hair_type": {"type": "string"},
                "clothing": {"type": "string"},
                "accessories": {"type": "string"},
                "notes": {"type": "string"},
                "photo_ids": {"type": "array"},
            },
            "required": [],
        },
        {
            "name": "monigotes",
            "description": (
                "Dice qué falta del siguiente monigote, de uno en uno. "
                "Cuando están todos, devuelve el resumen. "
                "Con confirmar, el cliente acepta ese resumen. No inventa datos ni precios."
            ),
            "parameters": {"confirmar": {"type": "boolean"}},
            "required": [],
        },
        {
            "name": "datos_cliente",
            "description": (
                "Guarda el nombre, la dirección de envío, el teléfono y el DNI del cliente. "
                "Si falta alguno, el mensaje dice cuál toca. "
                "Rechaza un teléfono, un código postal o un DNI que no valen. No inventa datos ni precios."
            ),
            "parameters": {
                "name": {"type": "string"},
                "street": {"type": "string"},
                "zip": {"type": "string"},
                "city": {"type": "string"},
                "phone": {"type": "string"},
                "vat": {"type": "string"},
            },
            "required": [],
        },
        {
            "name": "crear_pago",
            "description": (
                "Prepara el enlace de pago del pedido y reserva su semana. Devuelve el enlace (url), "
                "el importe y hasta cuándo está reservada la semana. Si falta algo, dice qué."
            ),
            "parameters": {},
            "required": [],
        },
        {
            "name": "escalar",
            "description": (
                "Pasa la conversación a una persona y deja el motivo: una queja (complaint), "
                "algo que no hacemos (out_of_scope), que el cliente pide hablar con una persona (person) "
                "o uno de los casos que el conocimiento dice que se pasan (knowledge). "
                "Si el caso no se pasa, sigue tú."
            ),
            "parameters": {
                "motivo": {"type": "string", "enum": list(escalation.TOOL_REASONS)},
                "reason": {"type": "string"},
            },
            "required": ["reason"],
        },
        {
            "name": "estado_pedido",
            "description": (
                "Etapa, semana y precio del pedido del cliente, tal como están, "
                "y el mensaje que le dices: en qué punto está y qué viene después."
            ),
            "parameters": {},
            "required": [],
        },
    ]


def call(env, name, arguments=None, conversation=None):
    """Ejecuta una herramienta. ``arguments`` es un diccionario, no texto del cliente."""
    if name not in TOOL_NAMES:
        return _fail(env, "unknown_tool", env._("No existe esa herramienta."))
    arguments = arguments or {}
    if not isinstance(arguments, dict):
        return _fail(env, "invalid", env._("Los argumentos tienen que ser un diccionario."))
    try:
        return _TOOLS[name](env, arguments, conversation)
    except ToolError as error:
        return {"ok": False, "error": error.code, "message": error.message}


def _fail(env, code, message):
    return {"ok": False, "error": code, "message": message}


def _reject_unknown(env, arguments, allowed):
    unknown = sorted(set(arguments) - set(allowed))
    if unknown:
        raise ToolError("unknown_argument", env._("Argumento no admitido: %(name)s.", name=", ".join(unknown)))


def _integer(env, value, label):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError("invalid", env._("%(label)s tiene que ser un número entero.", label=label))
    return value


def _text(env, value, label):
    if not isinstance(value, str):
        raise ToolError("invalid", env._("%(label)s tiene que ser un texto.", label=label))
    text = value.strip()
    if not text:
        raise ToolError("invalid", env._("%(label)s no puede estar vacío.", label=label))
    return text


def _boolean(env, value, label):
    if not isinstance(value, bool):
        raise ToolError("invalid", env._("%(label)s tiene que ser sí o no.", label=label))
    return value


def _need_conversation(env, conversation):
    if not conversation:
        raise ToolError("no_conversation", env._("Falta la conversación."))
    conversation.ensure_one()
    return conversation


def _order(env, conversation):
    conversation = _need_conversation(env, conversation)
    if not conversation.order_id:
        raise ToolError("no_order", conversation.env._("Esta conversación todavía no tiene pedido."))
    return conversation.order_id


def _ensure_order(env, conversation):
    conversation = _need_conversation(env, conversation)
    if conversation.order_id:
        return conversation.order_id
    env = conversation.env
    if not conversation.partner_id:
        sender_id = (conversation.instagram_user_id or "").strip()
        if conversation.channel == "instagram" and sender_id:
            conversation.partner_id = env["res.partner"]._pegote_for_instagram(sender_id)
        else:
            # Hasta que dé su nombre. No el de la prueba: «Precio» saldría como autor de sus mensajes.
            conversation.partner_id = env["res.partner"].create({"name": env._("Cliente")})
    channel = "instagram" if conversation.channel == "instagram" else "manual"
    order = env["sale.order"].create(
        {
            "partner_id": conversation.partner_id.id,
            "pegote_channel": channel,
            "user_id": env.user.id,
        }
    )
    conversation.order_id = order
    _remind_handoff(conversation, order)
    return order


def _remind_handoff(conversation, order):
    if conversation.handed_off and conversation.handoff_reason:
        order.pegote_hand_off(conversation.handoff_reason)


def _theme(env, value):
    if isinstance(value, bool):
        raise ToolError("invalid", env._("La temática no es válida."))
    if isinstance(value, int):
        theme = env["pegote.tematica"].browse(value).exists()
    elif isinstance(value, str) and value.strip():
        theme = env["pegote.tematica"].search([("name", "=", value.strip())], limit=1)
    else:
        raise ToolError("invalid", env._("La temática no es válida."))
    if not theme:
        raise ToolError(
            "unknown_theme",
            env._("Esa temática no está en el catálogo. No se crea una nueva desde aquí."),
        )
    return theme


def _week(env, week_id, order):
    week_id = _integer(env, week_id, env._("La semana"))
    week = env["pegote.semana"].browse(week_id).exists()
    if not week:
        raise ToolError("not_found", env._("Esa semana no existe."))
    if week.blocked:
        raise ToolError("blocked", env._("Esa semana está bloqueada."))
    if not capacity.has_room(week, exclude_orders=order):
        raise ToolError("no_room", env._("Esa semana no tiene hueco."))
    return week


def _quote_payload(order):
    if not order.pegote_size:
        return {"total": None, "currency": None, "manual": False}
    quote = order._pegote_get_quote()
    return {
        "total": quote.total,
        "currency": quote.currency.name if quote.priced else None,
        "manual": quote.manual,
    }


_CUSTOMER_LABELS = {
    "name": "nombre",
    "street": "dirección",
    "zip": "código postal",
    "city": "ciudad",
    "phone": "teléfono",
    "vat": "DNI",
}


def _week_number(week):
    """«semana 51», sin fechas: las fechas solo las da la herramienta en el turno."""
    return f"semana {week.date_start.isocalendar()[1]}" if week and week.date_start else None


def order_state(conversation):
    """Lo que hay guardado ahora en el pedido de la conversación, para el asistente.

    Va en cada turno porque el historial solo lleva el texto: sin esto, el modelo no
    ve que ya llamó a las herramientas y cree que dijo «guardado» sin guardar. Sin
    importes ni fechas: esos los da siempre la herramienta en el turno.
    """
    conversation.ensure_one()
    order = conversation.order_id
    if not order:
        return "Todavía no hay nada guardado: no hay pedido."
    env = conversation.env
    sizes = dict(order._fields["pegote_size"]._description_selection(env))
    theme = order.tematica_id.name
    lines = [
        f"Tamaño: {sizes.get(order.pegote_size) or 'sin elegir'}",
        f"Monigotes: {order.pegote_monigote_qty}",
        f"Marco: {'sí' if order.pegote_frame else 'no, o sin decidir'}",
        f"Temática: {theme or 'sin elegir'}",
        f"Detalles del cuadro: {order.pegote_details or 'ninguno'}",
        f"Semana: {_week_number(order.semana_id) or 'sin elegir'}",
    ]
    loose = conversation._customer_photos() - order.monigote_ids.photo_ids
    if loose:
        numbers = ", ".join(str(photo_id) for photo_id in loose.ids)
        lines.append(f"Fotos del cliente que aún no están en ninguna ficha: n.º {numbers}")
    figures = monigotes.status(order)
    if figures["confirmed"]:
        lines.append("Fichas de los monigotes: completas y confirmadas por el cliente")
    elif figures["complete"]:
        lines.append("Fichas de los monigotes: completas, falta que el cliente confirme el resumen")
    else:
        lines.append("Fichas de los monigotes: a medias")
    absent = customer.missing(order)
    if absent:
        lines.append("Datos del cliente que faltan: " + ", ".join(_CUSTOMER_LABELS[key] for key in absent))
    else:
        lines.append("Datos del cliente: completos")
    return "\n".join(f"- {line}" for line in lines)


def _precio(env, arguments, conversation):
    _reject_unknown(env, arguments, {"size", "monigotes", "frame"})
    if "size" not in arguments:
        raise ToolError("invalid", env._("Falta el tamaño."))
    size = arguments["size"]
    monigotes = arguments.get("monigotes", pricing.INCLUDED_MONIGOTES)
    frame = arguments.get("frame", False)
    if "monigotes" in arguments:
        monigotes = _integer(env, monigotes, env._("El número de monigotes"))
    if "frame" in arguments:
        frame = _boolean(env, frame, env._("El marco"))
    try:
        quote = pricing.compute_quote(env, size, monigotes, frame)
    except pricing.PricingError as error:
        raise ToolError("invalid", str(error)) from error
    payload = quote.as_dict()
    payload["ok"] = True
    return payload


def _disponibilidad(env, arguments, conversation):
    _reject_unknown(env, arguments, {"limit"})
    limit = arguments.get("limit", 4)
    if "limit" in arguments:
        limit = _integer(env, limit, env._("El límite"))
    if not 1 <= limit <= _MAX_WEEKS:
        raise ToolError("invalid", env._("El límite tiene que estar entre 1 y %(max)s.", max=_MAX_WEEKS))
    weeks = []
    for week in capacity.available_weeks(env, limit=limit):
        weeks.append(
            {
                "id": week.id,
                "name": week.name,
                "date_start": fields.Date.to_string(week.date_start),
                "date_end": fields.Date.to_string(week.date_end),
                "free": capacity.free_count(week),
            }
        )
    payload = {"ok": True, "weeks": weeks}
    if weeks:
        # Alberto (2026-12-12): se propone la primera libre; ¿para qué va a elegir una más tarde?
        payload["suggested_week_id"] = weeks[0]["id"]
        payload["note"] = env._(
            "Propón al cliente solo la primera semana (la más próxima con hueco) y pregúntale si le va bien. "
            "Enséñale las demás solo si esa no le encaja."
        )
    return payload


def _guardar_pedido(env, arguments, conversation):
    _reject_unknown(env, arguments, _ORDER_FIELDS)
    order = _ensure_order(env, conversation)
    vals = {}
    if "size" in arguments:
        size = arguments["size"]
        if size not in order._fields["pegote_size"].get_values(env):
            raise ToolError("invalid", env._("Tamaño desconocido."))
        vals["pegote_size"] = size
    if "monigotes" in arguments:
        monigotes = _integer(env, arguments["monigotes"], env._("El número de monigotes"))
        if monigotes < pricing.INCLUDED_MONIGOTES:
            raise ToolError("invalid", env._("Un Pegote lleva al menos un monigote."))
        vals["pegote_monigote_qty"] = monigotes
    if "frame" in arguments:
        vals["pegote_frame"] = _boolean(env, arguments["frame"], env._("El marco"))
    if "tematica" in arguments:
        vals["tematica_id"] = _theme(env, arguments["tematica"]).id
    custom_now = vals.get("pegote_size") == pricing.CUSTOM_SIZE and order.pegote_size != pricing.CUSTOM_SIZE
    if vals:
        order.write(vals)
    if "semana_id" in arguments:
        try:
            week = _week(env, arguments["semana_id"], order)
        except ToolError as error:
            if error.code in ("blocked", "no_room") and escalation.hand_off(conversation, "full_week", error.message):
                return {
                    "ok": False,
                    "error": error.code,
                    "handed_off": True,
                    "message": env._(escalation.HANDOFF_MESSAGE),
                }
            raise
        order.semana_id = week
    handed_off = custom_now and escalation.hand_off(conversation, "custom_size")
    payload = {
        "ok": True,
        "order_id": order.id,
        "order": order.name,
        "size": order.pegote_size or None,
        "monigotes": order.pegote_monigote_qty,
        "frame": order.pegote_frame,
        "tematica_id": order.tematica_id.id or None,
        "semana_id": order.semana_id.id or None,
        "phase": order.conversation_phase,
        "handed_off": conversation.handed_off,
        "message": env._(escalation.HANDOFF_MESSAGE) if handed_off else None,
    }
    payload.update(_quote_payload(order))
    return payload


def _photos(env, photo_ids, monigote, conversation):
    """Fotos para el monigote: solo las que mandó el cliente en esta conversación o ya son suyas.

    Un número de adjunto cualquiera no vale: podría ser el de otro cliente.
    """
    if isinstance(photo_ids, bool) or not isinstance(photo_ids, list):
        raise ToolError("invalid", env._("Las fotos tienen que ser una lista."))
    if not all(isinstance(photo_id, int) and not isinstance(photo_id, bool) for photo_id in photo_ids):
        raise ToolError("invalid", env._("Cada foto tiene que ser un identificador."))
    photos = env["ir.attachment"].browse(photo_ids).exists()
    if len(photos) != len(set(photo_ids)):
        raise ToolError("not_found", env._("Alguna foto no existe."))
    if photos - monigote.photo_ids - _conversation_photos(env, conversation):
        raise ToolError("not_found", env._("Alguna foto no es de esta conversación."))
    return photos


def _own_photos(photos, monigote):
    """Una foto que ya es de otro monigote (una foto de grupo) se copia para esta ficha.

    Cada ficha nombra y borra sus fotos; si compartieran el mismo adjunto, la de un
    monigote llevaría el nombre del otro y se perdería al borrar el otro. La copia
    no duplica el archivo: el almacén lo guarda una vez.
    """
    taken = photos.filtered(
        lambda photo: photo.res_model == monigote._name and photo.res_id and photo.res_id != monigote.id
    )
    copies = photos.browse()
    for photo in taken.sudo():
        copies |= photo.copy({"res_model": False, "res_id": False})
    return (photos - taken) | copies.with_env(photos.env)


def _conversation_photos(env, conversation):
    """Adjuntos que llegaron en esta conversación: los de sus mensajes, los avisos de Instagram y los suyos.

    Los de los mensajes siguen valiendo cuando ya están en la ficha de otro monigote
    (una foto de grupo sirve para varios).
    """
    if not conversation:
        return env["ir.attachment"]
    events = env["pegote.instagram.evento"].sudo().search([("conversation_id", "=", conversation.id)])
    return conversation.sudo()._customer_photos() | (
        env["ir.attachment"]
        .sudo()
        .search(
            [
                "|",
                "&",
                ("res_model", "=", "pegote.conversacion"),
                ("res_id", "=", conversation.id),
                "&",
                ("res_model", "=", "pegote.instagram.evento"),
                ("res_id", "in", events.ids),
            ]
        )
    )


def _guardar_monigote(env, arguments, conversation):
    allowed = {"monigote_id", "photo_ids", *_MONIGOTE_FIELDS}
    _reject_unknown(env, arguments, allowed)
    order = _order(env, conversation)
    vals = {}
    for fname in _MONIGOTE_FIELDS:
        if fname in arguments:
            vals[fname] = _text(env, arguments[fname], env._("El dato del monigote"))
    monigote = env["pegote.monigote"]
    if "monigote_id" in arguments:
        monigote = order.monigote_ids.browse(_integer(env, arguments["monigote_id"], env._("El monigote"))).exists()
        if monigote not in order.monigote_ids:
            raise ToolError("not_found", env._("Ese monigote no es de este pedido."))
        if vals:
            monigote.write(vals)
    else:
        if "name" not in vals:
            raise ToolError("invalid", env._("El monigote necesita un nombre."))
        monigote = env["pegote.monigote"].create({"order_id": order.id, **vals})
    if "photo_ids" in arguments:
        # Se añaden: una foto nueva no quita las que ya tenía la ficha.
        monigote.photo_ids |= _own_photos(_photos(env, arguments["photo_ids"], monigote, conversation), monigote)
    return {
        "ok": True,
        "monigote_id": monigote.id,
        "name": monigote.name or None,
        "hair_color": monigote.hair_color or None,
        "hair_type": monigote.hair_type or None,
        "clothing": monigote.clothing or None,
        "accessories": monigote.accessories or None,
        "notes": monigote.notes or None,
        "photo_ids": monigote.photo_ids.ids,
    }


def _payment_gaps(order):
    missing = []
    if order.pegote_stage not in _PAYABLE_STAGES:
        missing.append("stage")
    week = order.semana_id
    if not week:
        missing.append("week")
    elif week.blocked:
        missing.append("blocked")
    elif not capacity.has_room(week, exclude_orders=order):
        missing.append("room")
    if not order.pegote_size or not order._pegote_get_quote().priced:
        missing.append("price")
    return missing


def _crear_pago(env, arguments, conversation):
    _reject_unknown(env, arguments, set())
    order = _order(env, conversation)
    if not (order.pegote_stage == "pending_payment" and order.pegote_has_reservation):
        missing = _payment_gaps(order)
        if missing:
            return {
                "ok": False,
                "error": "payment_unavailable",
                "ready": False,
                "missing": missing,
                "stage": order.pegote_stage,
                "message": env._("Todavía no se puede preparar el enlace de pago."),
            }
        try:
            with env.cr.savepoint():
                order.action_pegote_payment_link()
        except UserError as error:
            raise ToolError("payment_unavailable", str(error)) from error
    return {
        "ok": True,
        "url": order.pegote_payment_url,
        "amount": order.amount_total,
        "currency": order.currency_id.name,
        "reserved_until": order._pegote_reserved_until_label(),
        "week": order.semana_id.name,
        "stage": order.pegote_stage,
    }


def _tematica(env, arguments, conversation):
    _reject_unknown(env, arguments, {"name", "fondo"})
    if "name" not in arguments and "fondo" not in arguments:
        raise ToolError("invalid", env._("Falta la temática o el fondo."))
    name = _text(env, arguments["name"], env._("La temática")) if "name" in arguments else None
    background = _text(env, arguments["fondo"], env._("El fondo")) if "fondo" in arguments else None
    decision = themes.assess(env, name=name, background=background)
    if decision["result"] == "new" and not escalation.enabled(env, "new_theme"):
        # «Piden temática nueva» apagado: se explica y se sigue, sin pasarla a una persona.
        decision.update(escalate=False, message=env._(themes.EXPLAIN_NEW_CATALOG))
    conversation = _need_conversation(env, conversation)
    order = conversation.order_id
    # Un fondo o un detalle que sí se hace queda apuntado en el pedido (Alberto, 2026-12-13).
    keep_detail = bool(background) and decision["result"] in ("continue", "new")
    if decision["tematica_id"] or decision["escalate"] or keep_detail:
        order = _ensure_order(env, conversation)
    if decision["tematica_id"]:
        order.tematica_id = decision["tematica_id"]
    if keep_detail:
        order._pegote_add_detail(background)
    if decision["escalate"]:
        conversation.write({"handed_off": True, "handoff_reason": decision["reason"]})
        order.pegote_hand_off(_handoff_note(env, decision))
    return {
        "ok": True,
        "result": decision["result"],
        "escalate": decision["escalate"],
        "message": decision["message"],
        "tematica_id": order.tematica_id.id if order and order.tematica_id else None,
        "tematica": order.tematica_id.name if order and order.tematica_id else None,
        "detalles": order.pegote_details or None if order else None,
        "handed_off": conversation.handed_off,
    }


def _handoff_note(env, decision):
    if not decision["message"]:
        return decision["reason"]
    return env._(
        "%(reason)s\n\nDile al cliente: %(message)s",
        reason=decision["reason"],
        message=decision["message"],
    )


def _monigotes(env, arguments, conversation):
    _reject_unknown(env, arguments, {"confirmar"})
    confirm = None
    if "confirmar" in arguments:
        confirm = _boolean(env, arguments["confirmar"], env._("La confirmación"))
    order = _order(env, conversation)
    if confirm is True:
        if not monigotes.complete(order):
            payload = monigotes.status(order)
            payload.update(ok=False, error="incomplete")
            return payload
        order.pegote_monigotes_confirmed = True
    elif confirm is False:
        order._pegote_forget_monigote_confirmation()
    payload = monigotes.status(order)
    payload["ok"] = True
    return payload


_CUSTOMER_FIELDS = {
    "name": "El nombre",
    "street": "La dirección",
    "zip": "El código postal",
    "city": "La ciudad",
    "phone": "El teléfono",
    "vat": "El DNI",
}


def _datos_cliente(env, arguments, conversation):
    _reject_unknown(env, arguments, set(_CUSTOMER_FIELDS))
    order = _order(env, conversation)
    values = {}
    for key, label in _CUSTOMER_FIELDS.items():
        if key in arguments:
            values[key] = _text(env, arguments[key], env._(label))
    return customer.apply(order, values)


def _escalar(env, arguments, conversation):
    _reject_unknown(env, arguments, {"reason", "motivo"})
    conversation = _need_conversation(env, conversation)
    if "reason" not in arguments:
        raise ToolError("invalid", env._("Falta el motivo."))
    reason = _text(env, arguments["reason"], env._("El motivo"))
    code = arguments.get("motivo", "out_of_scope")
    if code not in escalation.TOOL_REASONS:
        raise ToolError("invalid", env._("Ese motivo no existe."))
    if not escalation.hand_off(conversation, code, reason):
        raise ToolError("not_enabled", env._("Este caso no se pasa a una persona: sigue tú con el cliente."))
    return {
        "ok": True,
        "handed_off": True,
        "order_id": conversation.order_id.id or None,
        "message": env._(escalation.HANDOFF_MESSAGE),
    }


def _estado_pedido(env, arguments, conversation):
    _reject_unknown(env, arguments, set())
    conversation = _need_conversation(env, conversation)
    order = status.find_order(conversation)
    if not order:
        raise ToolError("no_order", conversation.env._(status.NO_ORDER))
    stage = order._get_pegote_portal_stage()
    phases = dict(order._fields["conversation_phase"]._description_selection(env))
    week = order._get_pegote_week_range() or None
    payload = {
        "ok": True,
        "order_id": order.id,
        "order": order.name,
        "stage": order.pegote_stage,
        "stage_label": stage["label"],
        "phase": order.conversation_phase,
        "phase_label": phases[order.conversation_phase],
        "week": week,
        "message": status.describe(order),
    }
    payload.update(_quote_payload(order))
    return payload


_TOOLS = {
    "precio": _precio,
    "disponibilidad": _disponibilidad,
    "guardar_pedido": _guardar_pedido,
    "tematica": _tematica,
    "guardar_monigote": _guardar_monigote,
    "monigotes": _monigotes,
    "datos_cliente": _datos_cliente,
    "crear_pago": _crear_pago,
    "escalar": _escalar,
    "estado_pedido": _estado_pedido,
}
