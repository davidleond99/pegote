from odoo import fields, models

PEGOTE_SIZES = [
    ("small", "Pequeño (27×19 cm)"),
    ("medium", "Mediano (33×24 cm)"),
    ("large", "Grande (41×33 cm)"),
    ("large_plus", "Grande Plus (38×55 cm)"),
    ("custom", "Personalizado"),
]

# Fases de la conversación con el cliente (embudo de venta, H3 y H5).
# No confundir con las etapas del pedido (P1.4).
CONVERSATION_PHASES = [
    ("information", "Información"),
    ("availability", "Disponibilidad"),
    ("customization", "Personalización"),
    ("quote", "Presupuesto"),
    ("payment", "Pago"),
    ("confirmation", "Confirmación"),
]

ORDER_CHANNELS = [
    ("manual", "Manual"),
    ("instagram", "Instagram"),
]


class SaleOrder(models.Model):
    _inherit = "sale.order"

    pegote_size = fields.Selection(PEGOTE_SIZES, string="Tamaño", tracking=True)
    tematica_id = fields.Many2one(
        "pegote.tematica", string="Temática", ondelete="restrict", tracking=True, index="btree_not_null"
    )
    pegote_frame = fields.Boolean(string="Con marco", default=False, tracking=True)
    semana_id = fields.Many2one(
        "pegote.semana", string="Semana de entrega", ondelete="restrict", tracking=True, index="btree_not_null"
    )
    conversation_phase = fields.Selection(
        CONVERSATION_PHASES, string="Fase de la conversación", required=True, default="information", tracking=True
    )
    pegote_channel = fields.Selection(
        ORDER_CHANNELS, string="Origen", required=True, default="manual", tracking=True, index=True
    )
