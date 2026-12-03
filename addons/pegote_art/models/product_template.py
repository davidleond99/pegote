from odoo import api, fields, models
from odoo.exceptions import ValidationError

from .sale_order import PEGOTE_SIZES

# Qué pieza del presupuesto es cada producto de Pegote (P1.8). El cotizador
# (services/pricing.py) busca los productos por pieza y tamaño, nunca por nombre.
PEGOTE_PRODUCT_KINDS = [
    ("canvas", "Lienzo"),
    ("extra_monigote", "Monigote extra"),
    ("frame", "Marco"),
]
# Piezas que dependen del tamaño del cuadro (el monigote extra cuesta igual en todos).
SIZED_KINDS = {"canvas", "frame"}


class ProductTemplate(models.Model):
    _inherit = "product.template"

    pegote_kind = fields.Selection(
        PEGOTE_PRODUCT_KINDS,
        string="Pieza de Pegote",
        index="btree_not_null",
        help="Qué parte del presupuesto de un Pegote es este producto. Lo usa el cotizador.",
    )
    pegote_size = fields.Selection(PEGOTE_SIZES, string="Tamaño del cuadro")

    @api.constrains("pegote_kind", "pegote_size", "active", "company_id")
    def _check_pegote_piece(self):
        for product in self.filtered("pegote_kind"):
            if product.pegote_kind in SIZED_KINDS and not product.pegote_size:
                raise ValidationError(self.env._("El lienzo y el marco necesitan un tamaño."))
            if product.pegote_kind not in SIZED_KINDS and product.pegote_size:
                raise ValidationError(self.env._("El monigote extra no depende del tamaño."))
            if not product.active:
                continue
            twins = self.search_count(
                [
                    ("id", "!=", product.id),
                    ("pegote_kind", "=", product.pegote_kind),
                    ("pegote_size", "=", product.pegote_size),
                    ("company_id", "in", [product.company_id.id, False]),
                ]
            )
            if twins:
                raise ValidationError(
                    self.env._(
                        "Ya hay un producto activo para «%(piece)s». Archiva el anterior antes de crear otro.",
                        piece=product.display_name,
                    )
                )
