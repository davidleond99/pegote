from odoo import models

# Apps de Odoo que siguen instaladas como dependencia y solo usa el usuario técnico.
# Fuera del modo desarrollador nadie las ve (ni «admin»): todos trabajan solo en «Pegote».
TECHNICAL_ROOT_MENUS = (
    "base.menu_administration",  # Ajustes
    "base.menu_management",  # Aplicaciones (tienda de módulos)
    "base.menu_tests",
    "account.menu_finance",  # Facturación
    "mail.menu_root_discuss",  # Conversaciones (Discuss)
    "utm.menu_link_tracker_root",
)


class IrUiMenu(models.Model):
    _inherit = "ir.ui.menu"

    def _visible_menu_ids(self, debug=False):
        visible_ids = super()._visible_menu_ids(debug)
        if debug:
            return visible_ids
        roots = [
            menu_id
            for xmlid in TECHNICAL_ROOT_MENUS
            if (menu_id := self.env["ir.model.data"]._xmlid_to_res_id(xmlid, raise_if_not_found=False))
        ]
        hidden = self.sudo().with_context(active_test=False).search([("id", "child_of", roots)]).ids
        return visible_ids - set(hidden)
