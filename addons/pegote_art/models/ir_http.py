from odoo import models

# Pantalla de entrada del equipo. Pasará al Inicio de Pegote (maqueta 3c) cuando exista.
HOME_ACTION = "pegote_art.action_pegote_orders"


class IrHttp(models.AbstractModel):
    _inherit = "ir.http"

    def session_info(self):
        """El equipo de Pegote entra directo a Pegote, no a la cuadrícula de apps.

        Solo si el usuario no tiene una acción de inicio propia (campo «Acción inicial»).
        """
        info = super().session_info()
        user = self.env.user
        if not info.get("home_action_id") and user._is_internal() and user.has_group("pegote_art.group_pegote_agent"):
            action = self.env.ref(HOME_ACTION, raise_if_not_found=False)
            info["home_action_id"] = action.id if action else False
        return info
