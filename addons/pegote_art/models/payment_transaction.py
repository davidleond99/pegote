from odoo import models

from ..services import payment


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    def _invoice_sale_orders(self):
        """Factura automática al pagar (``sale.automatic_invoice``, P2.3): los pedidos sin
        nombre, dirección o DNI del cliente no rompen el pago; quedan con una actividad."""
        return super(PaymentTransaction, self.with_context(pegote_invoice_skip_incomplete=True))._invoice_sale_orders()

    def _post_process(self):
        """Lo que pasa en el pedido según cómo acaba el cobro (P2.3, P2.4).

        - Pago hecho que confirma el pedido: mensaje de confirmación al cliente.
        - Pago hecho de un pedido que ya estaba pagado: pago duplicado, a revisar.
        - Pago rechazado: la semana sigue reservada y pasa a una persona («Falla un pago»).
        - Reembolso hecho: si es total, se cancela el pedido y se libera la semana.
        La confirmación en sí (``action_confirm``) y la factura las hace Odoo.
        """
        done = self.filtered(lambda tx: tx.state == "done" and payment.is_payment(tx))
        # Antes de que Odoo confirme: qué pedidos ya estaban pagados por otro cobro.
        already_paid = {tx: tx._pegote_paid_orders() for tx in done}
        result = super()._post_process()
        for tx in done:
            orders = tx.sale_order_ids
            already_paid[tx]._pegote_flag_duplicate_payment(tx)
            (orders.filtered(lambda order: order.state == "sale") - already_paid[tx])._pegote_notify_paid()
        for tx in self.filtered(lambda tx: tx.state == "error" and payment.is_payment(tx)):
            tx.sale_order_ids._pegote_payment_failed(tx)
        for tx in self.filtered(lambda tx: tx.state == "done" and tx.operation == "refund"):
            tx.source_transaction_id.sale_order_ids._pegote_refunded(tx)
        return result

    def _pegote_paid_orders(self):
        """Pedidos de este cobro que ya tenían otro cobro hecho."""
        self.ensure_one()
        return self.sale_order_ids.filtered(
            lambda order: order.transaction_ids.filtered(
                lambda other: other != self and other.state == "done" and payment.is_payment(other)
            )
        )
