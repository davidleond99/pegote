"""Datos de factura y envío (P3.7).

Nombre, dirección, teléfono y DNI. El DNI lo valida el mismo control que la
factura. El teléfono y el código postal se comprueban aquí. El país no se
pregunta: es el de la empresa. No calcula precios y no llama al modelo.
"""

import re

from odoo.exceptions import ValidationError

_ASK = {
    "name": "¿Cómo te llamas?",
    "street": "¿Cuál es la dirección de envío?",
    "zip": "¿Cuál es el código postal?",
    "city": "¿En qué ciudad está?",
    "phone": "¿Cuál es tu teléfono?",
    "vat": "¿Cuál es tu DNI?",
}
_RETRY = {
    "zip": "Ese código postal no es válido. ¿Me lo repites?",
    "phone": "Ese teléfono no es válido. ¿Me lo repites?",
    "vat": "Ese DNI no es válido. ¿Me lo repites?",
}
_PHONE = re.compile(r"^(?:\+34|0034)?([6-9]\d{8})$")
_SPACES = re.compile(r"[\s.\-()]")


def gaps(order):
    """Un código si falta algo para facturar y enviar. Vacío si está completo."""
    return ("customer",) if missing(order) else ()


def missing(order):
    """Qué falta, en el orden en que se pregunta. El país no entra: se pone solo."""
    partner = order.partner_invoice_id
    absent = []
    if _blank_name(order.env, partner):
        absent.append("name")
    if not (partner.street or "").strip():
        absent.append("street")
    if not (partner.zip or "").strip():
        absent.append("zip")
    if not (partner.city or "").strip():
        absent.append("city")
    if not (partner.phone or "").strip():
        absent.append("phone")
    if not (partner.commercial_partner_id.vat or "").strip():
        absent.append("vat")
    return absent


def apply(order, values):
    """Guarda los datos válidos y dice el siguiente, o por qué no valía uno."""
    order.ensure_one()
    partner = order.partner_invoice_id
    country = _country(order)
    invalid = None
    to_write = {}
    if "name" in values:
        to_write["name"] = values["name"].strip()
    if "street" in values:
        to_write["street"] = values["street"].strip()
    if "city" in values:
        to_write["city"] = values["city"].strip()
    if "zip" in values:
        zip_code = _normalize_zip(values["zip"], country)
        if zip_code:
            to_write["zip"] = zip_code
        else:
            invalid = invalid or "zip"
    if "phone" in values:
        phone = _normalize_phone(values["phone"])
        if phone:
            to_write["phone"] = phone
        else:
            invalid = invalid or "phone"
    if "vat" in values:
        stored = _normalize_vat(partner, country, values["vat"])
        if stored:
            to_write["vat"] = stored
            to_write["country_id"] = country.id
        else:
            invalid = invalid or "vat"
    if to_write and not partner.country_id:
        to_write["country_id"] = country.id
    if to_write:
        partner.write(to_write)
        _mirror_shipping(order, to_write)
    return _payload(order, invalid)


def _blank_name(env, partner):
    name = (partner.name or "").strip()
    return not name or name == env._("Cliente")


def _country(order):
    partner = order.partner_invoice_id
    return partner.country_id or order.company_id.country_id or order.env.ref("base.es")


def _normalize_zip(value, country):
    compact = re.sub(r"\s", "", value or "")
    if country.code == "ES":
        return compact if re.fullmatch(r"\d{5}", compact) else None
    return compact or None


def _normalize_phone(value):
    compact = _SPACES.sub("", value or "")
    match = _PHONE.fullmatch(compact)
    return match.group(1) if match else None


def _normalize_vat(partner, country, value):
    try:
        stored, _code = partner.env["res.partner"]._run_vat_checks(country, value.strip(), partner.name or "")
    except ValidationError:
        return None
    return stored or None


def _mirror_shipping(order, values):
    """La dirección y el teléfono también van al contacto de envío, si es otro."""
    shipping = order.partner_shipping_id
    invoice = order.partner_invoice_id
    if not shipping or shipping == invoice:
        return
    copied = {key: values[key] for key in ("street", "zip", "city", "country_id", "phone") if key in values}
    if copied:
        shipping.write(copied)


def _payload(order, invalid):
    pending = missing(order)
    if invalid:
        message = order.env._(_RETRY[invalid])
        ok = False
        error = f"invalid_{invalid}"
    else:
        message = _message(order, pending)
        ok = True
        error = None
    payload = {
        "ok": ok,
        "complete": not pending,
        "missing": pending[0] if pending else None,
        "message": message,
    }
    if error:
        payload["error"] = error
    return payload


def _message(order, pending):
    env = order.env
    if pending:
        return env._(_ASK[pending[0]])
    partner = order.partner_invoice_id
    body = "\n".join(
        [
            env._("Nombre: %(name)s", name=(partner.name or "").strip()),
            env._(
                "Dirección: %(street)s, %(zip)s %(city)s",
                street=(partner.street or "").strip(),
                zip=(partner.zip or "").strip(),
                city=(partner.city or "").strip(),
            ),
            env._("Teléfono: %(phone)s", phone=_phone_label(partner.phone)),
            env._("DNI: %(vat)s", vat=_vat_label(partner)),
        ]
    )
    return env._("Así quedan los datos de envío y factura:\n\n%(body)s", body=body)


def _phone_label(phone):
    digits = phone or ""
    if len(digits) == 9 and digits.isdigit():
        return f"{digits[:3]} {digits[3:6]} {digits[6:]}"
    return digits


def _vat_label(partner):
    vat = partner.commercial_partner_id.vat or ""
    code = partner.country_id.code or ""
    if code and vat.upper().startswith(code.upper()):
        return vat[len(code) :]
    return vat
