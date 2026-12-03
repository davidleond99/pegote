"""Factura desde el pedido (P2.5): nombre, dirección y DNI del cliente."""

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from .common import PegoteCase, table_price


@tagged("post_install", "-at_install", "pegote")
class TestInvoice(PegoteCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.week = cls._week(0, capacity=5)
        cls.billable = cls.env["res.partner"].create(
            {
                "name": "Lucía Cliente",
                "street": "C/ Ejemplo 12",
                "zip": "28001",
                "city": "Madrid",
                "country_id": cls.env.ref("base.es").id,
                "vat": "00000000T",
                "phone": "600 000 000",
            }
        )

    def _confirmed_order(self, partner, **values):
        order = self._order(partner_id=partner.id, semana_id=self.week.id, **values)
        order.action_confirm()
        return order

    def _invoice_with_wizard(self, order, user):
        """Lo que hace el botón «Crear factura» del pedido."""
        wizard = (
            self.env["sale.advance.payment.inv"]
            .with_user(user)
            .with_context(active_model="sale.order", active_ids=order.ids)
            .create({"advance_payment_method": "delivered"})
        )
        wizard.create_invoices()
        return order.invoice_ids

    def test_invoice_from_order_with_customer_data(self):
        order = self._confirmed_order(self.billable, pegote_frame=True, pegote_monigote_qty=2)
        invoice = self._invoice_with_wizard(order, self.agent)
        self.assertEqual(len(invoice), 1)
        self.assertEqual(invoice.partner_id, self.billable)
        self.assertEqual(invoice.partner_id.vat, "ES00000000T")
        self.assertEqual(invoice.invoice_origin, order.name)
        self.assertEqual(invoice.invoice_line_ids.mapped("name"), order.order_line.mapped("name"))
        self.assertAlmostEqual(invoice.amount_total, table_price("medium", 2, True))
        self.assertAlmostEqual(invoice.amount_total, order.amount_total)
        self.assertEqual(order.invoice_status, "invoiced")

    def test_invoice_requires_name_address_and_dni(self):
        order = self._confirmed_order(self.customer)  # solo nombre
        self.assertEqual(
            order._pegote_missing_invoice_data(),
            ["dirección", "código postal", "ciudad", "país", "DNI"],
        )
        with self.assertRaisesRegex(UserError, r"falta dirección, código postal, ciudad, país, DNI"):
            self._invoice_with_wizard(order, self.agent)
        self.assertFalse(order.invoice_ids)

    def test_down_payment_requires_customer_data(self):
        order = self._confirmed_order(self.customer)
        wizard = (
            self.env["sale.advance.payment.inv"]
            .with_user(self.agent)
            .with_context(active_model="sale.order", active_ids=order.ids)
            .create({"advance_payment_method": "fixed", "fixed_amount": 50.0})
        )
        with self.assertRaisesRegex(UserError, "falta"):
            wizard.create_invoices()
        self.assertFalse(order.invoice_ids)

    def test_agent_completes_customer_data_and_invoices(self):
        """El Agente da de alta al cliente, completa su DNI y dirección y factura."""
        customer = self.env["res.partner"].with_user(self.agent).create({"name": "Marta Ruiz"})
        order = self._confirmed_order(customer)
        customer.with_user(self.agent).write(
            {
                "street": "C/ Mayor 1",
                "zip": "41001",
                "city": "Sevilla",
                "country_id": self.env.ref("base.es").id,
                "vat": "00000000T",
            }
        )
        invoice = self._invoice_with_wizard(order, self.agent)
        self.assertEqual(invoice.partner_id, customer)

    def test_invoice_uses_invoice_address(self):
        """Cuenta la dirección de facturación del pedido; el DNI es el del cliente."""
        contact = self.env["res.partner"].create(
            {"name": "Facturación", "type": "invoice", "parent_id": self.billable.id}
        )
        order = self._confirmed_order(self.billable, partner_invoice_id=contact.id)
        self.assertIn("dirección", order._pegote_missing_invoice_data())
        self.assertNotIn("DNI", order._pegote_missing_invoice_data())
        contact.write(
            {"street": "C/ Otra 3", "zip": "08001", "city": "Barcelona", "country_id": self.env.ref("base.es").id}
        )
        self.assertFalse(order._pegote_missing_invoice_data())
        self.assertEqual(order._create_invoices().partner_id, contact)

    def test_automatic_invoice_on_payment_never_breaks_the_payment(self):
        """Factura automática al pagar (P2.3): sin datos no se factura, se avisa a una persona."""
        complete = self._confirmed_order(self.billable)
        incomplete = self._confirmed_order(self.customer)
        invoices = (complete | incomplete).with_context(pegote_invoice_skip_incomplete=True)._create_invoices()
        self.assertEqual(invoices.partner_id, self.billable)
        self.assertFalse(incomplete.invoice_ids)
        activity = self._activities(incomplete, "pegote_art.mail_activity_type_invoice_data")
        self.assertEqual(len(activity), 1)
        self.assertIn("DNI", activity.note)
        self.assertFalse(self._activities(complete, "pegote_art.mail_activity_type_invoice_data"))

    def test_payment_transaction_invoices_without_raising(self):
        method = self.env.ref("payment.payment_method_unknown")
        provider = self.env["payment.provider"].create(
            {
                "name": "Tarjeta (pruebas)",
                "code": "none",
                "state": "test",
                "payment_method_ids": [Command.set(method.ids)],
            }
        )
        method.active = True
        order = self._confirmed_order(self.customer)
        tx = self.env["payment.transaction"].create(
            {
                "provider_id": provider.id,
                "payment_method_id": method.id,
                "amount": order.amount_total,
                "currency_id": order.currency_id.id,
                "partner_id": order.partner_id.id,
                "reference": f"{order.name}-test",
                "sale_order_ids": [Command.set(order.ids)],
            }
        )
        tx._invoice_sale_orders()
        self.assertFalse(order.invoice_ids)
        self.assertTrue(self._activities(order, "pegote_art.mail_activity_type_invoice_data"))
