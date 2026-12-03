from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    pegote_generated = fields.Boolean(
        string="Del cotizador",
        copy=True,
        help="Línea calculada por el cotizador: se rehace al cambiar tamaño, monigotes o marco.",
    )
