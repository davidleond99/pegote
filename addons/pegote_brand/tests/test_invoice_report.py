"""Factura PDF (P2.5, maqueta «Pegote Sistema Taller» 3b · Factura PDF): datos del cliente."""

from lxml import etree

from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "pegote")
class TestInvoiceReport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.spain = cls.env.ref("base.es")
        cls.customer = cls.env["res.partner"].create(
            {
                "name": "Lucía Cliente",
                "street": "C/ Ejemplo 12",
                "zip": "28001",
                "city": "Madrid",
                "country_id": cls.spain.id,
                "vat": "00000000T",
                "phone": "600 000 000",
                "lang": "es_ES",
            }
        )
        product = cls.env["product.product"].create({"name": "Lienzo Mediano", "list_price": 230.0})
        cls.invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.customer.id,
                "invoice_origin": "S00009",
                "ref": "S00009",
                "invoice_line_ids": [(0, 0, {"product_id": product.id, "quantity": 1, "price_unit": 230.0})],
            }
        )
        cls.invoice.action_post()

    def _html(self):
        html, _ = self.env["ir.actions.report"]._render_qweb_html("account.account_invoices", self.invoice.ids)
        return html.decode()

    def test_tax_id_label(self):
        # Etiqueta en el idioma del documento (el del cliente): «NIF» en español.
        Partner = self.env["res.partner"].with_context(lang="es_ES")
        cases = [
            ({"vat": "00000000T"}, ("DNI", "00000000T")),
            ({"vat": "X0000000T"}, ("NIE", "X0000000T")),
            ({"vat": "B12345674", "is_company": True}, ("NIF", "B12345674")),
            ({}, (False, False)),
        ]
        for values, expected in cases:
            with self.subTest(values=values):
                partner = Partner.create({"name": "Cliente", "country_id": self.spain.id, **values})
                self.assertEqual(partner._get_pegote_tax_id(), expected)

    def test_tax_id_from_company_of_contact(self):
        Partner = self.env["res.partner"].with_context(lang="es_ES")
        company = Partner.create({"name": "Club", "is_company": True, "country_id": self.spain.id, "vat": "B12345674"})
        contact = Partner.create({"name": "Socio", "parent_id": company.id})
        self.assertEqual(contact._get_pegote_tax_id(), ("NIF", "B12345674"))

    def test_customer_box(self):
        html = self._html()
        self.assertIn("DNI 00000000T", html)
        self.assertNotIn("ES00000000T", html, "el DNI va sin prefijo de país")
        self.assertIn("600 000 000", html)
        self.assertIn("C/ Ejemplo 12", html)

    def test_information_row(self):
        html = self._html()
        self.assertIn("<strong>Pedido</strong>", html)
        self.assertNotIn('name="due_date"', html, "sin vencimiento: se paga al encargar")
        self.assertNotIn('name="reference"', html, "la referencia repite el pedido")

    def test_payment_communication_only_when_due(self):
        self.assertIn('name="payment_communication"', self._html())
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=self.invoice.ids
        ).create({})._create_payments()
        self.assertIn(self.invoice.payment_state, ("paid", "in_payment"))
        self.assertNotIn('name="payment_communication"', self._html())

    def test_taxes_column_only_with_several_taxes(self):
        self.assertNotIn('name="th_taxes"', self._html(), "un solo IVA: ya sale en los totales")
        other_tax = self.env["account.tax"].create({"name": "IVA 10 %", "amount": 10.0, "type_tax_use": "sale"})
        product = self.env["product.product"].create({"name": "Otro", "list_price": 10.0})
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.customer.id,
                "invoice_line_ids": [
                    (0, 0, {"product_id": self.invoice.invoice_line_ids.product_id.id, "price_unit": 230.0}),
                    (0, 0, {"product_id": product.id, "price_unit": 10.0, "tax_ids": [(6, 0, other_tax.ids)]}),
                ],
            }
        )
        html, _ = self.env["ir.actions.report"]._render_qweb_html("account.account_invoices", invoice.ids)
        self.assertIn('name="th_taxes"', html.decode())

    def test_invoice_form_single_main_action(self):
        """Formulario de factura del equipo: «Enviar» es la única acción en Vino y sin apuntes."""
        user = new_test_user(self.env, login="facturas_pegote", groups="base.group_user,account.group_account_invoice")
        arch = self.env["account.move"].with_user(user).get_views([(False, "form")])["views"]["form"]["arch"]
        doc = etree.fromstring(arch)
        highlighted = {
            button.get("name")
            for button in doc.xpath("//header/button[contains(concat(' ', @class, ' '), ' oe_highlight ')]")
        }
        self.assertNotIn("action_print_pdf", highlighted)
        self.assertNotIn("action_register_payment", highlighted)
        self.assertIn("action_invoice_sent", highlighted)
        self.assertFalse(doc.xpath("//button[@name='action_open_journal_items']"))
