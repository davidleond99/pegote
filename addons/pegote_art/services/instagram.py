"""Webhook de Instagram (P4.2).

Meta firma el cuerpo con el secreto de la app y puede entregar el mismo mensaje
más de una vez. Aquí se comprueba la firma y se separan los mensajes de texto.
Guardar y contestar lo hace ``pegote.instagram.evento``: primero guarda, y el
cron llama al asistente cuando la petición ya ha respondido. Las fotos no se
descargan (P4.3). El contacto no se crea (P4.4).

El secreto y el token de verificación van en el entorno, nunca en el repositorio
ni en la base de datos.
"""

import hashlib
import hmac
import json
import logging
import os

_logger = logging.getLogger(__name__)

APP_SECRET_ENV = "PEGOTE_META_APP_SECRET"
VERIFY_TOKEN_ENV = "PEGOTE_META_VERIFY_TOKEN"
_SIGNATURE_PREFIX = "sha256="


def app_secret():
    return (os.environ.get(APP_SECRET_ENV) or "").strip()


def verify_token():
    return (os.environ.get(VERIFY_TOKEN_ENV) or "").strip()


def signature_ok(body, header):
    """¿El cuerpo coincide con ``X-Hub-Signature-256`` y el secreto de la app?"""
    secret = app_secret()
    if not secret or not header or not header.startswith(_SIGNATURE_PREFIX):
        return False
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    provided = header[len(_SIGNATURE_PREFIX) :].strip().lower()
    return hmac.compare_digest(digest, provided)


def subscription_challenge(mode, token, challenge):
    """El texto que hay que devolver para dar de alta el webhook, o None si no cuadra."""
    expected = verify_token()
    if not expected or mode != "subscribe" or not token or not challenge:
        return None
    if not hmac.compare_digest(str(token), expected):
        return None
    return str(challenge)


def messages_from(raw):
    """Mensajes de un cliente en el aviso. Los ecos, los borrados y lo que no es Instagram, no."""
    try:
        payload = json.loads(raw.decode() or "null")
    except (UnicodeDecodeError, json.JSONDecodeError):
        _logger.warning("Webhook de Instagram con un cuerpo que no es JSON")
        return []
    if not isinstance(payload, dict) or payload.get("object") != "instagram":
        return []
    found = []
    for entry in payload.get("entry") or []:
        if not isinstance(entry, dict):
            continue
        for event in entry.get("messaging") or []:
            item = _message(event)
            if item:
                found.append(item)
    return found


def accept(env, raw):
    """Guarda lo que haya de nuevo. No llama al asistente."""
    env["pegote.instagram.evento"].sudo().accept_messages(messages_from(raw))


def _message(event):
    if not isinstance(event, dict):
        return None
    message = event.get("message")
    if not isinstance(message, dict) or message.get("is_echo") or message.get("is_deleted"):
        return None
    mid = message.get("mid")
    sender = (event.get("sender") or {}).get("id")
    if not mid or not sender:
        return None
    body = (message.get("text") or "").strip()
    attachments = []
    for attachment in message.get("attachments") or []:
        if not isinstance(attachment, dict):
            continue
        payload = attachment.get("payload") if isinstance(attachment.get("payload"), dict) else {}
        attachments.append({"type": attachment.get("type") or "", "url": payload.get("url") or ""})
    if not body and not attachments:
        return None
    return {
        "mid": str(mid),
        "sender_id": str(sender),
        "body": body,
        "has_media": bool(attachments),
        "media": attachments,
    }
