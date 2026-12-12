from odoo import Command

from . import controllers, models, report, wizards
from .services import stripe_setup

# Plan contable por defecto: PGC PYMEs 2008 (IVA). Pendiente de confirmar con el
# cliente si tributa en Canarias (IGIC), en cuyo caso sería un plan canario.
CHART_TEMPLATE = "es_pymes"


def _setup_pegote_prices(env):
    """Precios de Pegote con IVA incluido (como la tabla del cliente) y su IVA en los productos."""
    company = env.ref("base.main_company")
    if company.account_price_include != "tax_included" and not company.root_id._existing_accounting():
        company.account_price_include = "tax_included"
    if company.account_sale_tax_id:
        products = env["product.template"].search([("pegote_kind", "!=", False), ("taxes_id", "=", False)])
        products.write({"taxes_id": [Command.set(company.account_sale_tax_id.ids)]})


def _load_chart_template(env):
    company = env.ref("base.main_company")
    if company.chart_template != CHART_TEMPLATE and not company.root_id._existing_accounting():
        # Fija también país (España) y moneda (EUR) a partir del país fiscal.
        env["account.chart.template"].try_loading(CHART_TEMPLATE, company)
    _setup_pegote_prices(env)
    # Stripe (P2.1) después del plan contable: su diario es el banco que crea el plan.
    stripe_setup.configure(env)


SITE_LANG = "es_ES"


def _set_spanish_only(env):
    """El sitio es solo en español (P2.5): única lengua activa.

    Con el inglés archivado Odoo no puede elegirlo por el navegador (login, portal, correos)
    ni por el contexto de quien crea el contacto (MCP, cron, Instagram): cae siempre en el
    español, y los selectores de idioma desaparecen. Odoo no deja archivar una lengua que
    use algún usuario o contacto (también los técnicos: __system__, OdooBot, público), así
    que antes se pasan todos al español.
    """
    env["res.lang"]._activate_and_install_lang(SITE_LANG)
    env["ir.default"].set("res.partner", "lang", SITE_LANG)
    others = env["res.lang"].with_context(active_test=False).search([("code", "!=", SITE_LANG), ("active", "=", True)])
    if not others:
        return
    env["res.users"].with_context(active_test=False).search([("lang", "in", others.mapped("code"))]).write(
        {"lang": SITE_LANG}
    )
    env["res.partner"].with_context(active_test=False).search([("lang", "in", others.mapped("code"))]).write(
        {"lang": SITE_LANG}
    )
    others.write({"active": False})


def post_init_hook(env):
    """Idioma español, zona horaria, factura al pagar y plan contable español."""
    _set_spanish_only(env)
    # El pago con tarjeta factura solo (P2.3); sin datos para facturar, queda una actividad (P2.5).
    env["ir.config_parameter"].sudo().set_param("sale.automatic_invoice", True)
    env.ref("base.main_company").partner_id.write({"lang": "es_ES", "tz": "Europe/Madrid"})
    env.ref("base.user_admin").write({"lang": "es_ES", "tz": "Europe/Madrid"})

    if env.registry.loaded:
        _load_chart_template(env)
    else:
        # Durante una instalación, `account` carga el plan contable al terminar
        # (ir.module.module._register_hook). Sustituimos esa carga diferida por
        # la nuestra para no acabar con el plan genérico en USD.
        env.registry._auto_install_template = _load_chart_template
