"""Datos de factura y envío (P3.7).

Se piden de uno en uno: nombre, dirección, teléfono y DNI. El código postal,
el teléfono y el DNI que no valen no se guardan. Sin ellos no se pasa a pago.
No llama al modelo ni cita un precio.
"""

from odoo.tests import tagged

from odoo.addons.pegote_art.services import engine, tools
from odoo.addons.pegote_art.services.prompt import system_prompt

from .common import PegoteCase


@tagged("post_install", "-at_install", "pegote")
class TestCustomerData(PegoteCase):
    def _conversation(self):
        return self.env["pegote.conversacion"].with_user(self.agent).create({"name": "Cliente"})

    def _call(self, conversation, arguments=None):
        return tools.call(conversation.env, "datos_cliente", arguments, conversation)

    def test_one_field_at_a_time_and_invalid_values_are_rejected(self):
        conversation = self._conversation()
        self.assertEqual(self._call(conversation)["error"], "no_order")

        self._call_order(conversation)
        asked = self._call(conversation)
        self.assertIn("¿Cómo te llamas?", asked["message"])
        self.assertNotIn("teléfono", asked["message"])
        self.assertNotIn("Odoo", asked["message"])

        street = self._call(conversation, {"name": "Ana López"})
        self.assertIn("dirección de envío", street["message"])
        self.assertEqual(conversation.partner_id.name, "Ana López")

        postal = self._call(conversation, {"street": "C/ Mayor 1"})
        self.assertIn("código postal", postal["message"])

        rejected_zip = self._call(conversation, {"zip": "2800"})
        self.assertEqual(rejected_zip["error"], "invalid_zip")
        self.assertIn("código postal no es válido", rejected_zip["message"])
        self.assertFalse(conversation.partner_id.zip)

        city = self._call(conversation, {"zip": "28 001"})
        self.assertEqual(conversation.partner_id.zip, "28001")
        self.assertIn("ciudad", city["message"])

        phone = self._call(conversation, {"city": "Madrid"})
        self.assertIn("teléfono", phone["message"])

        rejected_phone = self._call(conversation, {"phone": "12"})
        self.assertEqual(rejected_phone["error"], "invalid_phone")
        self.assertFalse(conversation.partner_id.phone)

        dni = self._call(conversation, {"phone": "+34 600 111 222"})
        self.assertEqual(conversation.partner_id.phone, "600111222")
        self.assertIn("DNI", dni["message"])

        rejected_vat = self._call(conversation, {"vat": "123"})
        self.assertEqual(rejected_vat["error"], "invalid_vat")
        self.assertIn("DNI no es válido", rejected_vat["message"])
        self.assertFalse(conversation.partner_id.vat)

        done = self._call(conversation, {"vat": "00000000T"})
        partner = conversation.partner_id
        self.assertTrue(done["complete"])
        self.assertEqual(partner.vat, "ES00000000T")
        self.assertEqual(partner.country_id.code, "ES")
        self.assertEqual(partner.street, "C/ Mayor 1")
        self.assertEqual(partner.city, "Madrid")
        message = done["message"]
        self.assertIn("Así quedan los datos de envío y factura:", message)
        self.assertIn("Nombre: Ana López", message)
        self.assertIn("Dirección: C/ Mayor 1, 28001 Madrid", message)
        self.assertIn("Teléfono: 600 111 222", message)
        self.assertIn("DNI: 00000000T", message)
        self.assertNotIn("Odoo", message)
        self.assertNotIn("€", message)

        updated = self._call(conversation, {"phone": "0034611222333"})
        self.assertEqual(partner.phone, "611222333")
        self.assertIn("Teléfono: 611 222 333", updated["message"])
        self.assertEqual(engine.reply(conversation), engine.PENDING_REPLY)

    def test_prompt_asks_for_invoice_and_shipping_data(self):
        body = system_prompt(self.env)
        self.assertIn("datos_cliente", body)
        self.assertIn("dirección de envío", body)
        self.assertNotIn("Odoo", body)
        self.assertNotIn("€", body)

    def _call_order(self, conversation):
        tools.call(conversation.env, "guardar_pedido", {"size": "small", "monigotes": 1}, conversation)
