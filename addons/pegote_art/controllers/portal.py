from odoo.http import request, route

from odoo.addons.sale.controllers.portal import CustomerPortal


class PegoteCustomerPortal(CustomerPortal):
    """El cliente no tiene cuenta: solo abre su pedido o su factura con el enlace (token).

    Decisión del cliente del 2026-12-10. Sin «Mis pedidos» ni las páginas de cuenta.
    """

    @route()
    def home(self, **kw):
        # Solo el equipo tiene sesión: su inicio es el backoffice.
        return request.redirect("/odoo")

    def _get_page_view_values(self, document, access_token, values, session_history, no_breadcrumbs, **kwargs):
        # Odoo fuerza las migas con token para invitar a registrarse; aquí no hay cuenta a la que ir.
        return super()._get_page_view_values(document, access_token, values, session_history, True, **kwargs)
