from odoo import models


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    def _invoice_sale_orders(self):
        """Factura automática al pagar (``sale.automatic_invoice``, P2.3): los pedidos sin
        nombre, dirección o DNI del cliente no rompen el pago; quedan con una actividad."""
        return super(PaymentTransaction, self.with_context(pegote_invoice_skip_incomplete=True))._invoice_sale_orders()
