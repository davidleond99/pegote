from odoo import api, fields, models


class PegoteMonigote(models.Model):
    """Monigote (personaje) de un pedido, con sus datos de personalización y fotos.

    El precio base incluye uno; los extra los cuenta el cotizador (P1.9).
    """

    _name = "pegote.monigote"
    _description = "Monigote"
    _order = "order_id, sequence, id"

    order_id = fields.Many2one("sale.order", string="Pedido", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Nombre o referencia", help="Cómo lo llama el cliente: «Papá», «Lucía»…")
    hair_color = fields.Char(string="Color de pelo")
    hair_type = fields.Char(string="Tipo de pelo", help="Liso, rizado, corto, recogido, calvo…")
    clothing = fields.Text(string="Ropa")
    accessories = fields.Text(string="Accesorios")
    notes = fields.Text(string="Otros detalles")
    photo_ids = fields.Many2many(
        "ir.attachment",
        "pegote_monigote_photo_rel",
        "monigote_id",
        "attachment_id",
        string="Fotos de referencia",
        copy=False,  # al duplicar un pedido no se comparten fotos entre monigotes
    )
    photo_count = fields.Integer(string="Nº de fotos", compute="_compute_photo_count")

    @api.depends("photo_ids")
    def _compute_photo_count(self):
        for monigote in self:
            monigote.photo_count = len(monigote.photo_ids)

    @api.depends("name", "order_id.monigote_ids")
    def _compute_display_name(self):
        for monigote in self:
            # En el formulario, un monigote nuevo aún puede no estar en la lista del pedido.
            siblings = monigote.order_id.monigote_ids.ids
            position = siblings.index(monigote.id) + 1 if monigote.id in siblings else 0
            label = self.env._("Monigote %(position)s", position=position) if position else self.env._("Monigote")
            monigote.display_name = f"{label} · {monigote.name}" if monigote.name else label

    @api.model_create_multi
    def create(self, vals_list):
        monigotes = super().create(vals_list)
        monigotes._link_photos()
        return monigotes

    def write(self, vals):
        result = super().write(vals)
        if "photo_ids" in vals:
            self._link_photos()
        return result

    def _link_photos(self):
        """Ata las fotos al monigote: heredan sus permisos y se borran con él."""
        for monigote in self:
            # Solo fotos sueltas (subidas sin registro o a otro modelo); las de otro
            # monigote no se reasignan.
            unlinked = monigote.photo_ids.filtered(
                lambda att, monigote=monigote: att.res_model != monigote._name or not att.res_id
            )
            if unlinked:
                unlinked.sudo().write({"res_model": monigote._name, "res_id": monigote.id})
