from odoo.exceptions import AccessError, MissingError, ValidationError
from odoo.http import request, route

from odoo.addons.sale.controllers.portal import CustomerPortal
from odoo.addons.sale.controllers.portal import PaymentPortal as SalePaymentPortal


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


class PegotePaymentPortal(SalePaymentPortal):
    """El enlace del pedido solo cobra mientras tiene que pagarse (P2.4).

    Con la reserva caducada, el pedido ya pagado o cancelado, no se crea ningún cobro: así no
    hay pagos de un enlace viejo ni dobles pagos desde una pestaña que se quedó abierta.
    """

    @route()
    def portal_order_transaction(self, order_id, access_token, **kwargs):
        try:
            order_sudo = self._document_check_access("sale.order", order_id, access_token)
        except (AccessError, MissingError):
            return super().portal_order_transaction(order_id, access_token, **kwargs)
        if not order_sudo._has_to_be_paid():
            raise ValidationError(
                request.env._("Este enlace de pago ya no está activo. Escríbenos por Instagram y te ayudamos.")
            )
        return super().portal_order_transaction(order_id, access_token, **kwargs)
