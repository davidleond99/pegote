"""Monigotes por conversación (P3.6).

Se piden de uno en uno: nombre, pelo, ropa y una foto. Al terminar, el resumen
lo confirma el cliente. Si luego cambia un dato, hay que confirmarlo otra vez.
No llama al modelo ni cita un precio.
"""

import base64

from odoo.tests import tagged

from odoo.addons.pegote_art.services import engine, tools
from odoo.addons.pegote_art.services.prompt import system_prompt

from .common import PegoteCase


@tagged("post_install", "-at_install", "pegote")
class TestMonigoteConversation(PegoteCase):
    def _conversation(self):
        return self.env["pegote.conversacion"].with_user(self.agent).create({"name": "Prueba P3.6"})

    def _call(self, conversation, name, arguments=None):
        return tools.call(conversation.env, name, arguments, conversation)

    def _photo(self, conversation, name):
        return (
            self.env["ir.attachment"]
            .with_user(conversation.env.user)
            .create(
                {
                    "name": name,
                    "datas": base64.b64encode(b"png"),
                    "res_model": "pegote.conversacion",
                    "res_id": conversation.id,
                }
            )
        )

    def _fill(self, conversation, monigote_id, name, clothing="Camiseta roja", accessories=None, notes=None):
        values = {
            "monigote_id": monigote_id,
            "name": name,
            "hair_color": "Castaño",
            "hair_type": "Corto",
            "clothing": clothing,
            "photo_ids": [self._photo(conversation, f"{name}.png").id],
        }
        if accessories:
            values["accessories"] = accessories
        if notes:
            values["notes"] = notes
        self._call(conversation, "guardar_monigote", values)

    def test_one_monigote_at_a_time_then_the_customer_confirms_the_summary(self):
        conversation = self._conversation()
        self.assertEqual(self._call(conversation, "monigotes")["error"], "no_order")
        self._call(conversation, "guardar_pedido", {"size": "small", "monigotes": 2})

        first = self._call(conversation, "monigotes")
        self.assertFalse(first["complete"])
        self.assertIn("monigote 1", first["message"])
        self.assertNotIn("monigote 2", first["message"])

        created = self._call(conversation, "guardar_monigote", {"name": "Papá"})
        hair = self._call(conversation, "monigotes")
        self.assertIn("color es el pelo de Papá", hair["message"])
        self.assertNotIn("monigote 2", hair["message"])
        self._fill(conversation, created["monigote_id"], "Papá", accessories="gafas", notes="lentes")

        second = self._call(conversation, "monigotes")
        self.assertIn("monigote 2", second["message"])
        self.assertNotIn("Papá", second["message"])
        mama = self._call(conversation, "guardar_monigote", {"name": "Mamá"})
        early = self._call(conversation, "monigotes", {"confirmar": True})
        self.assertFalse(early["ok"])
        self.assertEqual(early["error"], "incomplete")
        self.assertFalse(conversation.order_id.pegote_monigotes_confirmed)
        self._fill(conversation, mama["monigote_id"], "Mamá", clothing="Vestido azul")

        summary = self._call(conversation, "monigotes")
        self.assertTrue(summary["ok"])
        self.assertTrue(summary["complete"])
        self.assertFalse(summary["confirmed"])
        self.assertIn("1. Papá.", summary["message"])
        self.assertIn("Pelo Castaño, Corto.", summary["message"])
        self.assertIn("Ropa: Camiseta roja.", summary["message"])
        self.assertIn("Accesorios: gafas.", summary["message"])
        self.assertIn("Notas: lentes.", summary["message"])
        self.assertIn("1 foto.", summary["message"])
        self.assertIn("2. Mamá.", summary["message"])
        self.assertIn("Ropa: Vestido azul.", summary["message"])
        self.assertIn("¿Lo confirmas así?", summary["message"])
        self.assertNotIn("Odoo", summary["message"])
        self.assertNotIn("€", summary["message"])

        refused = self._call(conversation, "monigotes", {"confirmar": False})
        self.assertIn("¿Lo confirmas así?", refused["message"])
        confirmed = self._call(conversation, "monigotes", {"confirmar": True})
        self.assertTrue(confirmed["confirmed"])
        self.assertTrue(conversation.order_id.pegote_monigotes_confirmed)
        self.assertTrue(confirmed["message"].startswith("Quedan confirmados así:"))
        self.assertEqual(engine.reply(conversation), engine.PENDING_REPLY)

        papa = conversation.order_id.monigote_ids.filtered(lambda monigote: monigote.name == "Papá")
        papa.clothing = "Abrigo"
        self.assertFalse(conversation.order_id.pegote_monigotes_confirmed)
        again = self._call(conversation, "monigotes")
        self.assertIn("Abrigo", again["message"])
        self.assertIn("¿Lo confirmas así?", again["message"])
        self.assertFalse(again["confirmed"])

    def test_prompt_asks_for_one_monigote_at_a_time(self):
        body = system_prompt(self.env)
        self.assertIn("de uno en uno", body)
        self.assertIn("monigotes", body)
        self.assertNotIn("Odoo", body)
        self.assertNotIn("€", body)
        self.assertNotIn("190", body)
