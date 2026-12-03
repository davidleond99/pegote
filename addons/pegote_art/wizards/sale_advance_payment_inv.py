from odoo import models


class SaleAdvancePaymentInv(models.TransientModel):
    _inherit = "sale.advance.payment.inv"

    def _create_invoices(self, sale_orders):
        # Los anticipos (a mano o por un pago parcial) no pasan por sale.order._create_invoices:
        # misma comprobación de nombre, dirección y DNI (P2.5).
        if self.advance_payment_method == "delivered":
            return super()._create_invoices(sale_orders)
        orders = sale_orders._pegote_filter_invoiceable()
        if not orders:
            return self.env["account.move"]
        return super()._create_invoices(orders)
