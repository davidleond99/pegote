"""Simulador del asistente (P3.2).

Un canal ficticio donde se escribe como el cliente. La respuesta sale siempre
de services.engine.reply, la misma función que usará Instagram. Un escenario
guarda las frases del cliente y las vuelve a pasar por esa función.
"""

from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.pegote_art.services import engine

from .common import PegoteCase

PRECIO_LINE = "Hola! ¿Cuánto cuesta un cuadro con 2 personas esquiando?"


@tagged("post_install", "-at_install", "pegote")
class TestSimulator(PegoteCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.precio = cls.env.ref("pegote_art.escenario_precio")

    def _conversation(self, **values):
        return self.env["pegote.conversacion"].with_user(self.agent).create(values)

    def _customer_lines(self, conversation):
        return conversation.message_ids.filtered(lambda message: message.role == "customer").mapped("body")

    def test_simulator_screens_say_their_menu(self):
        """La barra lateral marca «Asistente», también tras «Nueva prueba»."""
        menu = "pegote_art.menu_pegote_simulator"
        model = self.env["pegote.conversacion"].with_user(self.agent)
        self.assertEqual(model.action_open_simulator()["context"]["pegote_menu"], menu)
        self.assertEqual(self._conversation().action_new()["context"]["pegote_menu"], menu)
        self.env.ref(menu)

    def test_starter_scenarios_match_the_mockup(self):
        self.assertEqual(self.precio.line_ids.body, PRECIO_LINE)
        for xmlid in ("escenario_precio", "escenario_tematica", "escenario_queja"):
            scenario = self.env.ref(f"pegote_art.{xmlid}")
            text = " ".join(scenario.line_ids.mapped("body"))
            self.assertTrue(scenario.line_ids)
            self.assertNotIn("Odoo", scenario.name)
            self.assertNotIn("Odoo", text)

    def test_reply_states_no_invented_price(self):
        self.assertNotIn("Odoo", engine.PENDING_REPLY)
        self.assertNotIn("€", engine.PENDING_REPLY)
        self.assertNotRegex(engine.PENDING_REPLY, r"\d")

    def test_sending_as_the_customer_is_answered_by_the_engine(self):
        conversation = self._conversation()
        orders = self.env["sale.order"].search([])
        with patch(
            "odoo.addons.pegote_art.models.pegote_conversacion.reply", return_value="Respuesta de prueba"
        ) as mocked:
            conversation.post_customer_text("Hola")
        mocked.assert_called_once()
        self.assertEqual(mocked.call_args.args[0], conversation)
        self.assertEqual(conversation.message_ids.mapped("role"), ["customer", "assistant"])
        self.assertEqual(conversation.message_ids.mapped("body"), ["Hola", "Respuesta de prueba"])
        self.assertEqual(conversation.message_ids[0].user_id, self.agent)
        self.assertFalse(conversation.message_ids[1].user_id)
        self.assertEqual(self.env["sale.order"].search([]), orders)
        self.assertEqual(conversation.channel, "simulator")

    def test_blank_message_is_not_sent(self):
        conversation = self._conversation()
        with self.assertRaises(UserError):
            conversation.post_customer_text("   ")
        self.assertFalse(conversation.message_ids)

    def test_empty_message_cannot_be_stored(self):
        conversation = self._conversation()
        with self.assertRaises(ValidationError):
            self.env["pegote.mensaje"].create({"conversation_id": conversation.id, "role": "customer", "body": "  "})
            self.env.flush_all()

    def test_composer_stores_first_and_answers_after(self):
        conversation = self._conversation()
        self.assertTrue(conversation.send_simulator_text("  ¿Tenéis hueco?  "))
        self.assertEqual(conversation.message_ids.mapped("role"), ["customer"])
        self.assertEqual(self._customer_lines(conversation), ["¿Tenéis hueco?"])
        self.assertTrue(conversation.answer_simulator())
        self.assertEqual(conversation.message_ids.mapped("role"), ["customer", "assistant"])
        self.assertEqual(conversation.message_ids[-1].body, engine.PENDING_REPLY)

    def test_composer_does_not_answer_twice(self):
        conversation = self._conversation()
        conversation.send_simulator_text("Hola")
        conversation.answer_simulator()
        self.assertFalse(conversation.answer_simulator())
        self.assertEqual(conversation.message_count, 2)

    def test_composer_only_works_in_the_simulator(self):
        conversation = self._conversation()
        conversation.sudo().channel = "instagram"
        with self.assertRaises(UserError):
            conversation.send_simulator_text("Hola")
        with self.assertRaises(UserError):
            conversation.answer_simulator()
        self.assertFalse(conversation.message_ids)

    def test_start_play_returns_lines_without_answering(self):
        conversation = self._conversation()
        start = self.precio.with_user(self.agent).start_play(conversation.id)
        self.assertEqual(start, {"conversation_id": conversation.id, "lines": [PRECIO_LINE]})
        self.assertEqual(conversation.scenario_id, self.precio)
        self.assertFalse(conversation.message_ids)

    def test_play_reuses_the_open_empty_conversation(self):
        conversation = self._conversation(name="Prueba nueva")
        action = self.precio.with_context(pegote_conversation_id=conversation.id).action_play()
        self.assertEqual(action["res_id"], conversation.id)
        self.assertEqual(conversation.scenario_id, self.precio)
        self.assertEqual(conversation.name, "Precio")
        self.assertEqual(self._customer_lines(conversation), [PRECIO_LINE])
        self.assertEqual(conversation.message_count, 2)

    def test_play_opens_another_conversation_when_the_current_one_has_messages(self):
        conversation = self._conversation()
        conversation.post_customer_text("Ya hemos hablado")
        action = self.precio.with_context(pegote_conversation_id=conversation.id).action_play()
        self.assertNotEqual(action["res_id"], conversation.id)
        played = self.env["pegote.conversacion"].browse(action["res_id"])
        self.assertEqual(self._customer_lines(played), [PRECIO_LINE])
        self.assertEqual(self._customer_lines(conversation), ["Ya hemos hablado"])

    def test_scenario_without_lines_does_not_play(self):
        scenario = self.env["pegote.escenario"].create({"name": "Vacío P3.2"})
        with self.assertRaises(UserError):
            scenario.action_play()

    def test_saved_scenario_replays_customer_lines_through_the_engine(self):
        conversation = self._conversation()
        conversation.post_customer_text("Primera")
        conversation.post_customer_text("Segunda")
        scenario = conversation.save_as_scenario("Dos frases")
        self.assertEqual(scenario.line_ids.mapped("body"), ["Primera", "Segunda"])
        fresh = self._conversation()
        action = scenario.with_context(pegote_conversation_id=fresh.id).action_play()
        played = self.env["pegote.conversacion"].browse(action["res_id"])
        self.assertEqual(self._customer_lines(played), ["Primera", "Segunda"])
        answers = played.message_ids.filtered(lambda message: message.role == "assistant").mapped("body")
        self.assertEqual(answers, [engine.PENDING_REPLY, engine.PENDING_REPLY])

    def test_save_needs_a_customer_message_and_a_name(self):
        conversation = self._conversation()
        with self.assertRaises(UserError):
            conversation.action_open_save_scenario()
        with self.assertRaises(UserError):
            conversation.save_as_scenario("   ")
        conversation.post_customer_text("Cuadro de pádel")
        action = conversation.action_open_save_scenario()
        self.assertEqual(action["context"]["default_name"], "Cuadro de pádel")
        long_one = self._conversation()
        long_one.post_customer_text("Quiero un cuadro enorme con todos mis primos en la montaña")
        self.assertEqual(len(long_one._suggested_scenario_name()), 40)
        self.assertTrue(long_one._suggested_scenario_name().endswith("…"))

    def test_two_scenarios_cannot_share_a_name(self):
        self.env["pegote.escenario"].create({"name": "Repetido P3.2"})
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.env["pegote.escenario"].create({"name": "Repetido P3.2"})

    def test_menu_opens_the_simulator_for_the_team(self):
        menu = self.env.ref("pegote_art.menu_pegote_simulator")
        self.assertEqual(menu.with_context(lang="es_ES").name, "Asistente")
        visible = self.env["ir.ui.menu"].with_user(self.agent)._visible_menu_ids()
        self.assertIn(menu.id, visible)
        action = self.env["pegote.conversacion"].with_user(self.agent).action_open_simulator()
        conversation = self.env["pegote.conversacion"].browse(action["res_id"])
        self.assertEqual(conversation.channel, "simulator")
        views = conversation.with_user(self.agent).get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn("Escribe como si fueras un cliente", views)
        self.assertIn("pegote_sim_composer", views)
        self.assertIn("pegote_sim_scenarios", views)
        self.assertNotIn("Odoo", views)
        # Sin botón «Nuevo»: una prueba sin guardar mandaba el mensaje sin conversación (staging, 2026-12-14).
        self.assertIn('create="false"', views)
