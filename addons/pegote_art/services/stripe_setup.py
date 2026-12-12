"""Proveedor de pago Stripe (P2.1) a partir de las variables de entorno del servidor.

Las claves no viven en el repo (regla 5): el contenedor recibe
``PEGOTE_STRIPE_SECRET_KEY``, ``PEGOTE_STRIPE_PUBLISHABLE_KEY`` y, si hay webhook,
``PEGOTE_STRIPE_WEBHOOK_SECRET``. Hasta H6 solo se aceptan claves de pruebas.
Solo se cobra con tarjeta, el pago es completo y no se guardan tarjetas.
"""

import logging
import os

from odoo import Command

_logger = logging.getLogger(__name__)

SECRET_ENV = "PEGOTE_STRIPE_SECRET_KEY"
PUBLISHABLE_ENV = "PEGOTE_STRIPE_PUBLISHABLE_KEY"
WEBHOOK_ENV = "PEGOTE_STRIPE_WEBHOOK_SECRET"

TEST_SECRET_PREFIXES = ("sk_test_", "rk_test_")
TEST_PUBLISHABLE_PREFIX = "pk_test_"


def keys_from_env(environ=None):
    """Claves del entorno, sin espacios. Vacías si no están."""
    environ = os.environ if environ is None else environ
    return {
        "secret": (environ.get(SECRET_ENV) or "").strip(),
        "publishable": (environ.get(PUBLISHABLE_ENV) or "").strip(),
        "webhook": (environ.get(WEBHOOK_ENV) or "").strip(),
    }


def are_test_keys(keys):
    """¿Son claves de pruebas? Las reales llegan en H6, con su propio paso."""
    return keys["secret"].startswith(TEST_SECRET_PREFIXES) and keys["publishable"].startswith(TEST_PUBLISHABLE_PREFIX)


def configure(env, keys=None):
    """Deja Stripe en modo de pruebas con solo «Tarjeta». Devuelve si lo ha activado.

    Sin claves (o con claves reales) no toca nada: el proveedor sigue como estaba.
    """
    keys = keys_from_env() if keys is None else keys
    provider = env.ref("payment.payment_provider_stripe", raise_if_not_found=False)
    if not provider:
        return False
    if not (keys["secret"] and keys["publishable"]):
        _logger.info("Stripe sin claves en el entorno: el proveedor no se activa")
        return False
    if not are_test_keys(keys):
        _logger.warning("Stripe: solo se aceptan claves de pruebas hasta H6. No se activa")
        return False
    card = env.ref("payment.payment_method_card")
    values = {
        "stripe_secret_key": keys["secret"],
        "stripe_publishable_key": keys["publishable"],
        "payment_method_ids": [Command.set(card.ids)],
        "allow_tokenization": False,
        "capture_manually": False,
        "is_published": True,
    }
    if keys["webhook"]:
        values["stripe_webhook_secret"] = keys["webhook"]
    provider = provider.sudo()
    provider.write(values)
    if provider.state != "test":
        provider.write({"state": "test"})
    (card + card.brand_ids).sudo().write({"active": True})
    return True
