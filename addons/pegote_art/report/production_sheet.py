from odoo import api, models
from odoo.exceptions import AccessError


class ReportProductionSheet(models.AbstractModel):
    """Ficha de producción (P2.8): datos y fotos de cada monigote, solo para el taller."""

    _name = "report.pegote_art.report_production_sheet"
    _description = "Ficha de producción"

    @api.model
    def _get_report_values(self, docids, data=None):
        if not self.env.su and not self.env.user.has_group("pegote_art.group_pegote_agent"):
            raise AccessError(self.env._("La ficha de producción es solo del taller."))
        docs = self.env["sale.order"].browse(docids or []).exists()
        docs.check_access("read")
        return {
            "doc_ids": docs.ids,
            "doc_model": "sale.order",
            "docs": docs,
        }
