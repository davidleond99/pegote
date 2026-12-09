"""Webhook de Instagram (P4.2 y P4.3).

Meta firma el cuerpo con el secreto de la app y puede entregar el mismo mensaje
más de una vez. Aquí se comprueba la firma y se separan los mensajes. El texto
se guarda y el cron llama al asistente cuando la petición ya ha respondido.
La foto se descarga en esta misma petición: el enlace caduca. El contacto
se vincula por el ID de Instagram (P4.4).

El secreto y el token de verificación van en el entorno, nunca en el repositorio
ni en la base de datos.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request

_logger = logging.getLogger(__name__)

APP_SECRET_ENV = "PEGOTE_META_APP_SECRET"
VERIFY_TOKEN_ENV = "PEGOTE_META_VERIFY_TOKEN"
_SIGNATURE_PREFIX = "sha256="
_FETCH_TIMEOUT = 15
_PHOTO_EXT = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/heic": ".heic",
}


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
    """Guarda lo que haya de nuevo y descarga las fotos. No llama al asistente."""
    env["pegote.instagram.evento"].sudo().accept_messages(messages_from(raw))


def fetch_image(url):
    """Bytes y tipo de una foto, o None. Solo http(s): el enlace lo manda Meta y caduca."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        _logger.warning("Foto de Instagram con un enlace que no se puede descargar")
        return None
    request = urllib.request.Request(url, headers={"User-Agent": "Pegote"})
    try:
        with urllib.request.urlopen(request, timeout=_FETCH_TIMEOUT) as response:
            header = (response.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            raw = response.read()
    except (urllib.error.URLError, OSError, ValueError):
        _logger.warning("No se pudo descargar una foto de Instagram")
        return None
    mimetype = _image_type(raw, header)
    if not raw or not mimetype:
        _logger.warning("La descarga de Instagram no era una foto")
        return None
    return raw, mimetype


def store_photos(env, event, media):
    """Descarga cada foto y la deja en el aviso. No guarda el enlace, que caduca."""
    notes = []
    saved = 0
    for item in media or []:
        kind = (item.get("type") or "").lower()
        if kind != "image":
            if kind:
                notes.append({"type": kind})
            continue
        fetched = fetch_image(item.get("url") or "")
        if not fetched:
            notes.append({"type": "image", "saved": False})
            continue
        raw, mimetype = fetched
        saved += 1
        env["ir.attachment"].sudo().create(
            {
                "name": f"Instagram · {saved}{_PHOTO_EXT.get(mimetype, '.jpg')}",
                "datas": base64.b64encode(raw),
                "mimetype": mimetype,
                "res_model": event._name,
                "res_id": event.id,
            }
        )
        notes.append({"type": "image", "saved": True})
    event.media = json.dumps(notes, ensure_ascii=False) if notes else False


def _image_type(raw, header):
    if header.startswith("image/") and header in _PHOTO_EXT:
        return header
    if raw.startswith(b"\x89PNG\r\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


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
