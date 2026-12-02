from odoo.http import request

from odoo.addons.sale.controllers.portal import CustomerPortal


class PegoteCustomerPortal(CustomerPortal):
    """Inicio del portal con los pedidos de Pegote (maqueta «Pegote Cliente» 1b)."""

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        # Sin contadores es la carga de /my; con ellos, la llamada JSON de las tarjetas estándar.
        if not counters:
            values.update(self._prepare_pegote_home_values())
        return values

    def _prepare_pegote_home_values(self):
        partner = request.env.user.partner_id
        SaleOrder = request.env["sale.order"]
        if not SaleOrder.has_access("read"):
            return {"pegote_orders": SaleOrder, "pegote_summary": False}
        # Presupuestos enviados y pedidos confirmados, como en /my/quotes y /my/orders.
        domain = [
            ("partner_id", "child_of", [partner.commercial_partner_id.id]),
            ("state", "in", ["sent", "sale"]),
        ]
        # La búsqueda respeta las reglas del portal; sudo solo para leer temática y semana.
        orders = SaleOrder.search(domain, order="date_order desc").sudo()
        return {
            "pegote_orders": orders,
            "pegote_summary": SaleOrder.sudo()._get_pegote_portal_summary(orders) if orders else False,
            "pegote_first_name": (partner.name or "").split(" ")[0],
        }
