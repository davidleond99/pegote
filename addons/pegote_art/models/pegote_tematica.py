from odoo import api, fields, models


class PegoteTematica(models.Model):
    """Temática ya realizada (deporte o diseño) que sirve de referencia para un Pegote.

    Con una temática del catálogo solo se personalizan los colores de fondo y los
    monigotes; si el cliente pide algo que no está aquí, es una temática nueva y la
    atiende una persona. La imagen es el diseño de referencia y los elementos dicen
    qué se puede incorporar y qué no (los generales, sin temática, valen para todas).
    """

    _name = "pegote.tematica"
    _description = "Temática de Pegote"
    _inherit = ["image.mixin"]
    _order = "sequence, name"

    name = fields.Char(string="Temática", required=True, translate=True)
    sequence = fields.Integer(default=10)
    active = fields.Boolean(default=True)
    kind = fields.Selection(
        [("sport", "Deporte"), ("design", "Diseño")],
        string="Tipo",
        required=True,
        default="sport",
    )
    description = fields.Text(
        string="Notas de estilo",
        translate=True,
        help="Cómo se suele resolver esta temática: composición, colores habituales, detalles…",
    )
    element_ids = fields.One2many("pegote.tematica.elemento", "tematica_id", string="Elementos")

    _name_unique = models.Constraint("UNIQUE(name)", "Ya existe una temática con ese nombre.")

    def _get_elements(self, rule=None):
        """Elementos propios de la temática más los generales, opcionalmente de una regla."""
        self.ensure_one()
        domain = [("tematica_id", "in", [False, self.id])]
        if rule:
            domain.append(("rule", "=", rule))
        return self.env["pegote.tematica.elemento"].search(domain)


class PegoteTematicaElemento(models.Model):
    """Elemento que se puede (o no) incorporar a un Pegote.

    Sin temática es una regla general del estilo Pegote (p. ej. no se hacen fondos
    figurativos); con temática, solo aplica a ella.
    """

    _name = "pegote.tematica.elemento"
    _description = "Elemento permitido o prohibido de una temática"
    _order = "tematica_id, rule, sequence, id"

    tematica_id = fields.Many2one(
        "pegote.tematica",
        string="Temática",
        ondelete="cascade",
        index="btree_not_null",
        help="Vacío: regla general para todas las temáticas.",
    )
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Elemento", required=True, translate=True)
    rule = fields.Selection(
        [("allowed", "Permitido"), ("forbidden", "Prohibido")],
        string="Regla",
        required=True,
        default="allowed",
    )
    note = fields.Text(
        string="Aclaración", translate=True, help="Matiz o alternativa que se le puede ofrecer al cliente."
    )

    @api.depends("name", "rule")
    def _compute_display_name(self):
        labels = dict(self._fields["rule"]._description_selection(self.env))
        for element in self:
            element.display_name = (
                f"{element.name} ({labels[element.rule]})" if element.name and element.rule else element.name
            )
