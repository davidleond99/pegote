"""Llamada al modelo de IA (P3.10).

El asistente conversa; el código calcula. Aquí se le pasa al modelo el prompt
publicado, las herramientas y la conversación, y se ejecutan las herramientas
que pide hasta que contesta con texto. Antes de devolver ese texto se comprueba
que no nombra el software ni da un importe, una fecha o una semana que no hayan
salido de las herramientas o de la propia conversación. Si algo falla, el
cliente recibe un texto fijo y la conversación pasa a una persona.

La clave va en la variable de entorno ``PEGOTE_CLAUDE_API_KEY`` (nunca en el
repositorio ni en la base de datos). Sin clave no se llama al modelo.

Historial: en cada turno se reenvía solo el texto de los mensajes guardados,
más un mensaje de sistema con lo que hay guardado en el pedido (``tools.order_state``),
para que el modelo no crea que no guardó lo que sí guardó. Dentro de un turno, la
respuesta del modelo vuelve tal cual entre herramienta y herramienta (así lo exige
el razonamiento del modelo).
"""

import datetime
import json
import logging
import os
import re
from dataclasses import dataclass, field

import odoo.modules.module
from odoo.exceptions import UserError, ValidationError

from . import escalation, guard, tools
from .prompt import PRIVATE_RULES, system_prompt

_logger = logging.getLogger(__name__)

API_KEY_ENV = "PEGOTE_CLAUDE_API_KEY"
EVAL_ENV = "PEGOTE_RUN_EVAL"
# Ajustables por parámetro del sistema sin tocar el código.
MODEL_PARAM = "pegote_art.claude_model"
EFFORT_PARAM = "pegote_art.claude_effort"
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_EFFORT = "medium"
EFFORTS = ("low", "medium", "high")
MAX_TOKENS = 16000
# Vueltas de herramientas por mensaje del cliente. Más es un bucle: lo ve una persona.
MAX_ROUNDS = 8
# Si el modelo declina, el servidor prueba con otro modelo dentro de la misma llamada.
FALLBACK_BETA = "server-side-fallback-2026-07-01"
TIMEOUT_SECONDS = 90

ERROR_MESSAGE = (
    "Ahora mismo no puedo contestarte bien. Se lo paso a una persona del equipo, "
    "que te escribe por aquí en cuanto pueda."
)

_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
_SOFTWARE = re.compile(r"\bodoo\b", re.IGNORECASE)
_AMOUNT = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?\s*(?:€|euros?\b)"
    r"|€\s*(\d{1,3}(?:\.\d{3})+|\d+)(?:,(\d{1,2}))?",
    re.IGNORECASE,
)
_DATE = re.compile(r"\b(\d{1,2})\s+de\s+(" + "|".join(_MONTHS) + r")\b", re.IGNORECASE)
_RANGE = re.compile(r"\bdel?\s+(\d{1,2})\s+al\s+(\d{1,2})\s+de\s+(" + "|".join(_MONTHS) + r")\b", re.IGNORECASE)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_WEEK = re.compile(r"\bsemana\s+(\d{1,2})\b", re.IGNORECASE)
_LINK = re.compile(r"(?:https?://|www\.)[^\s<>\"']+", re.IGNORECASE)
# Las herramientas con nombre de palabra normal («precio», «tematica») no cuentan: solo las internas.
_INTERNAL = re.compile(r"\b(" + "|".join(name for name in tools.TOOL_NAMES if "_" in name) + r")\b", re.IGNORECASE)
# Frases de las reglas fijas privadas. Si una sale tal cual, el asistente está enseñando sus instrucciones.
_RULE_SENTENCES = tuple(
    sentence.strip().lower()
    for rule in PRIVATE_RULES
    for sentence in re.split(r"(?<=[.:])\s+", rule)
    if len(sentence.strip()) >= 40
)


@dataclass
class Result:
    """Lo que contesta el asistente a un mensaje y las herramientas que ha usado."""

    text: str
    trace: list = field(default_factory=list)
    failure: str | None = None
    # Lo que dijo el filtro del último mensaje del cliente (``services.guard``).
    verdict: str | None = None


def api_key():
    return (os.environ.get(API_KEY_ENV) or "").strip()


def eval_enabled():
    """La batería de conversaciones (``scripts/eval.sh``) pide llamar al modelo de verdad."""
    return os.environ.get(EVAL_ENV) == "1"


def configured():
    """¿Se llama al modelo? Hace falta la clave.

    En los tests solo si se ejecuta la batería: la suite normal no gasta llamadas
    aunque la clave esté puesta.
    """
    if not api_key():
        return False
    return eval_enabled() or not odoo.modules.module.current_test


def make_client():
    """Cliente de la API. Los tests lo sustituyen por uno falso."""
    import anthropic

    return anthropic.Anthropic(api_key=api_key(), timeout=TIMEOUT_SECONDS, max_retries=2)


def settings(env):
    params = env["ir.config_parameter"].sudo()
    model = (params.get_param(MODEL_PARAM) or DEFAULT_MODEL).strip()
    effort = (params.get_param(EFFORT_PARAM) or DEFAULT_EFFORT).strip()
    if effort not in EFFORTS:
        effort = DEFAULT_EFFORT
    return model, effort


def tool_schemas(env):
    """Las herramientas de ``services.tools`` con el formato que espera la API."""
    schemas = []
    for tool in tools.definitions(env):
        schemas.append(
            {
                "name": tool["name"],
                "description": tool["description"],
                "input_schema": {
                    "type": "object",
                    "properties": tool["parameters"],
                    "required": list(tool["required"]),
                    "additionalProperties": False,
                },
            }
        )
    return schemas


def history(conversation):
    """La conversación guardada, solo texto, empezando por el cliente. Sin lo que bloqueó el filtro.

    Una foto del cliente va como «[foto n.º 12]»: el modelo no la ve, pero sabe
    que ha llegado y con qué número guardarla en la ficha del monigote.
    """
    messages = []
    for message in conversation.message_ids.sorted(lambda line: (line.create_date, line.id)):
        if message.blocked:
            continue
        role = "user" if message.role == "customer" else "assistant"
        if not messages and role == "assistant":
            continue
        content = message.body
        if role == "user" and message.photo_ids:
            content += "\n" + " ".join(f"[foto n.º {photo_id}]" for photo_id in message.sudo().photo_ids.ids)
        if messages and messages[-1]["role"] == role:
            messages[-1]["content"] += f"\n\n{content}"
        else:
            messages.append({"role": role, "content": content})
    return messages


def respond(conversation, client=None):
    """Contesta al último mensaje del cliente. Nunca lanza: si algo falla, pasa a una persona."""
    conversation.ensure_one()
    messages = history(conversation)
    if not messages or messages[-1]["role"] != "user":
        return Result(text="")
    trace = []
    verdict = None
    try:
        client = client or make_client()
        blocked_reply, verdict = guard.screen(conversation, client)
        if blocked_reply:
            return Result(text=blocked_reply, verdict=verdict)
        result = _converse(conversation, client, messages, trace)
    except Exception as error:
        _logger.exception("El asistente no pudo responder en la conversación %s", conversation.id)
        result = _fail(conversation, trace, f"error:{type(error).__name__}")
    result.verdict = verdict
    return result


STATE_NOTE = (
    "Estado del pedido ahora mismo, leído del sistema (no lo escribe el cliente):\n{state}\n\n"
    "Lo que aparece aquí ya está guardado de verdad, aunque en tus mensajes anteriores no se vea "
    "la herramienta que lo guardó. No te disculpes por mensajes anteriores ni digas que algo no se "
    "había guardado. Si algo falta aquí, guárdalo con su herramienta, también si antes le dijiste al cliente "
    "que ya estaba, y sigue sin mencionarlo. No le copies esta lista al cliente."
)


def _converse(conversation, client, messages, trace):
    """Bucle con el modelo: ejecuta las herramientas que pide hasta que contesta con texto."""
    env = conversation.env
    # Mensaje de sistema tras el último del cliente: no rompe la caché del prompt ni del historial.
    messages = [*messages, {"role": "system", "content": STATE_NOTE.format(state=tools.order_state(conversation))}]
    model, effort = settings(env)
    request = {
        "model": model,
        "max_tokens": MAX_TOKENS,
        "system": system_prompt(env),
        "tools": tool_schemas(env),
        "output_config": {"effort": effort},
        "cache_control": {"type": "ephemeral"},
        "betas": [FALLBACK_BETA],
        "fallbacks": "default",
    }
    for _round in range(MAX_ROUNDS):
        response = client.beta.messages.create(messages=messages, **request)
        stop = response.stop_reason
        if stop == "refusal":
            return _fail(conversation, trace, "refusal")
        if stop == "max_tokens":
            return _fail(conversation, trace, "max_tokens")
        calls = [block for block in response.content if block.type == "tool_use"]
        if stop == "pause_turn" or calls:
            messages.append({"role": "assistant", "content": response.content})
            if calls:
                messages.append({"role": "user", "content": _run_tools(conversation, calls, trace)})
            continue
        text = "\n\n".join(block.text for block in response.content if block.type == "text").strip()
        if not text:
            # Si una herramienta acaba de pasarla a una persona, su mensaje es lo que se le dice.
            handed = _handoff_message(trace)
            if handed:
                return Result(text=handed, trace=trace)
            return _fail(conversation, trace, "empty")
        problem = check_reply(text, trace, conversation)
        if problem:
            return _fail(conversation, trace, f"guard:{problem}", text)
        return Result(text=text, trace=trace)
    return _fail(conversation, trace, "too_many_rounds")


def _handoff_message(trace):
    for step in reversed(trace):
        output = step["output"]
        if isinstance(output, dict) and output.get("handed_off") and output.get("message"):
            return output["message"]
    return None


def _run_tools(conversation, calls, trace):
    """Ejecuta cada herramienta en su propio punto de guardado y devuelve todos los resultados juntos."""
    env = conversation.env
    results = []
    for call in calls:
        arguments = call.input if isinstance(call.input, dict) else {}
        try:
            with env.cr.savepoint():
                output = tools.call(env, call.name, arguments, conversation)
        except (UserError, ValidationError) as error:
            output = {"ok": False, "error": "invalid", "message": str(error)}
        trace.append({"name": call.name, "input": arguments, "output": output})
        results.append(
            {
                "type": "tool_result",
                "tool_use_id": call.id,
                "content": json.dumps(output, ensure_ascii=False, default=str),
            }
        )
    return results


def _fail(conversation, trace, reason, text=None):
    """Texto fijo al cliente y la conversación a una persona, con el motivo."""
    _logger.warning("Asistente sin respuesta válida (%s) en la conversación %s", reason, conversation.id)
    detail = reason if not text else f"{reason} · {text[:300]}"
    escalation.hand_off(conversation, "assistant_error", detail)
    return Result(text=conversation.env._(ERROR_MESSAGE), trace=trace, failure=reason)


# --- Comprobación de la respuesta ----------------------------------------------------


def check_reply(text, trace, conversation=None):
    """Por qué no vale la respuesta, o None.

    No vale si nombra el software, una herramienta interna o copia las reglas
    fijas. Los importes y los enlaces solo valen si salieron de las herramientas
    o ya los dijo el asistente: lo que escribe el cliente («me dijisteis 50 €»,
    un enlace pegado) no se repite. Las fechas y las semanas valen también si
    las dijo el cliente.
    """
    if _SOFTWARE.search(text):
        return "software"
    if _INTERNAL.search(text):
        return "internal"
    ours = json.dumps([step["output"] for step in trace], ensure_ascii=False, default=str)
    sources = ours
    if conversation is not None:
        lines = conversation.message_ids
        ours += "\n" + "\n".join(lines.filtered(lambda line: line.role != "customer").mapped("body"))
        sources += "\n" + "\n".join(lines.mapped("body"))
    lowered, seen = text.lower(), sources.lower()
    if any(sentence in lowered and sentence not in seen for sentence in _RULE_SENTENCES):
        return "leak"
    amounts = _known_amounts(trace) | set(_amounts(ours))
    for amount in _amounts(text):
        if not any(abs(amount - known) < 0.005 for known in amounts):
            return "amount"
    days = _known_days(sources)
    for day in _days(text):
        if day not in days:
            return "date"
    weeks = {int(number) for number in _WEEK.findall(sources)} | _iso_weeks(sources)
    for number in _WEEK.findall(text):
        if int(number) not in weeks:
            return "week"
    for link in _LINK.findall(text):
        if link.rstrip(".,;:!?)") not in ours:
            return "link"
    return None


def _amounts(text):
    values = []
    for match in _AMOUNT.finditer(text):
        whole, cents = (match.group(1), match.group(2)) if match.group(1) else (match.group(3), match.group(4))
        value = int(whole.replace(".", ""))
        if cents:
            value += int(cents.ljust(2, "0")) / 100
        values.append(float(value))
    return values


def _known_amounts(trace):
    numbers = set()

    def walk(value):
        if isinstance(value, bool):
            return
        if isinstance(value, int | float):
            numbers.add(round(float(value), 2))
        elif isinstance(value, dict):
            for item in value.values():
                walk(item)
        elif isinstance(value, list | tuple):
            for item in value:
                walk(item)

    for step in trace:
        walk(step["output"])
    return numbers


def _days(text):
    """(día, mes) de cada fecha escrita: «14 de diciembre» y los dos extremos de «del 14 al 20 de…»."""
    found = set()
    for match in _RANGE.finditer(text):
        month = _MONTHS.index(match.group(3).lower()) + 1
        found.add((int(match.group(1)), month))
        found.add((int(match.group(2)), month))
    for match in _DATE.finditer(text):
        found.add((int(match.group(1)), _MONTHS.index(match.group(2).lower()) + 1))
    return found


def _known_days(sources):
    """Fechas que ya se conocen: las escritas y cada día de las semanas que dan las herramientas."""
    known = _days(sources)
    for year, month, day in _ISO_DATE.findall(sources):
        start = datetime.date(int(year), int(month), int(day))
        for offset in range(7):
            moment = start + datetime.timedelta(days=offset)
            known.add((moment.day, moment.month))
    return known


def _iso_weeks(sources):
    weeks = set()
    for year, month, day in _ISO_DATE.findall(sources):
        weeks.add(datetime.date(int(year), int(month), int(day)).isocalendar()[1])
    return weeks
