from psycopg2 import IntegrityError

from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from .common import TEAM_GROUPS


@tagged("post_install", "-at_install", "pegote")
class TestOrderHistory(TransactionCase):
    """P1.6: identificador único, historial (chatter) y actividades de seguimiento."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_p16", groups=TEAM_GROUPS)
        cls.customer = cls.env["res.partner"].create({"name": "Cliente P1.6"})

    def _order(self, **values):
        return self.env["sale.order"].with_user(self.agent).create({"partner_id": self.customer.id, **values})

    def _messages(self, order):
        """Mensajes del historial del pedido, del más reciente al más antiguo."""
        self.env.flush_all()
        self.env.cr.precommit.run()  # el seguimiento de campos se publica antes del commit
        return self.env["mail.message"].search(
            [("model", "=", "sale.order"), ("res_id", "=", order.id)], order="id desc"
        )

    def _notes(self, order):
        return [str(body) for body in self._messages(order).mapped("body") if body]

    # --- Identificador ---------------------------------------------------------------

    def test_reference_comes_from_sequence(self):
        first, second = self._order(), self._order()
        self.assertTrue(first.name.startswith("S"))
        self.assertNotEqual(first.name, second.name)

    def test_reference_is_unique_per_company(self):
        order = self._order()
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self._order(name=order.name)
            self.env.flush_all()

    def test_copy_gets_new_reference(self):
        order = self._order()
        self.assertNotEqual(order.copy().name, order.name)

    # --- Historial -------------------------------------------------------------------

    def test_stage_change_is_tracked(self):
        order = self._order()
        self._messages(order)  # cambios en la misma transacción que la creación no se registran
        order.pegote_stage = "quote"
        tracking = self._messages(order).tracking_value_ids.filtered(
            lambda value: value.field_id.name == "pegote_stage"
        )
        self.assertEqual(tracking.old_value_char, "Consulta")
        self.assertEqual(tracking.new_value_char, "Presupuesto")

    def test_monigote_added_is_logged(self):
        order = self._order()
        order.write({"monigote_ids": [Command.create({"name": "Papá"}), Command.create({"name": "Lucía"})]})
        note = self._notes(order)[0]
        self.assertIn("Monigote añadido", note)
        self.assertIn("Monigote 1 · Papá", note)
        self.assertIn("Monigote 2 · Lucía", note)

    def test_monigote_change_is_logged(self):
        order = self._order(monigote_ids=[Command.create({"name": "Papá", "hair_color": "Castaño"})])
        order.monigote_ids.write({"hair_color": "Rubio", "clothing": "Camiseta del Betis"})
        note = self._notes(order)[0]
        self.assertIn("Monigote modificado", note)
        self.assertIn("Color de pelo: Castaño → Rubio", note)
        self.assertIn("Ropa: — → Camiseta del Betis", note)

    def test_unchanged_monigote_is_not_logged(self):
        order = self._order(monigote_ids=[Command.create({"name": "Papá", "hair_color": "Castaño"})])
        before = len(self._notes(order))
        order.monigote_ids.write({"hair_color": "Castaño", "sequence": 20})
        self.assertEqual(len(self._notes(order)), before)

    def test_monigote_removed_is_logged(self):
        order = self._order(monigote_ids=[Command.create({"name": "Papá"}), Command.create({"name": "Lucía"})])
        order.write({"monigote_ids": [Command.delete(order.monigote_ids[1].id)]})
        note = self._notes(order)[0]
        self.assertIn("Monigote quitado", note)
        self.assertIn("Monigote 2 · Lucía", note)

    def test_monigotes_created_with_order_are_not_logged(self):
        order = self._order(monigote_ids=[Command.create({"name": "Papá"})])
        self.assertFalse([note for note in self._notes(order) if "Monigote" in note])
        # El contexto interno no se queda pegado al pedido: lo siguiente sí se registra.
        order.write({"monigote_ids": [Command.create({"name": "Lucía"})]})
        self.assertIn("Monigote 2 · Lucía", self._notes(order)[0])

    def test_log_is_escaped(self):
        order = self._order()
        order.write({"monigote_ids": [Command.create({"name": "<b>Papá</b>"})]})
        self.assertIn("&lt;b&gt;Papá&lt;/b&gt;", self._notes(order)[0])

    def test_tracking_disable_skips_log(self):
        order = self._order()
        before = len(self._notes(order))
        order.with_context(tracking_disable=True).write({"monigote_ids": [Command.create({"name": "Papá"})]})
        self.assertEqual(len(self._notes(order)), before)

    # --- Actividades -----------------------------------------------------------------

    def test_pegote_activity_types_are_for_orders(self):
        for xmlid in (
            "pegote_art.mail_activity_type_ask_photos",
            "pegote_art.mail_activity_type_quote_followup",
            "pegote_art.mail_activity_type_payment_reminder",
        ):
            self.assertEqual(self.env.ref(xmlid).res_model, "sale.order")

    def test_agent_schedules_and_completes_activity(self):
        order = self._order()
        activity_type = self.env.ref("pegote_art.mail_activity_type_ask_photos")
        activity = order.activity_schedule(activity_type_id=activity_type.id, user_id=self.agent.id)
        self.assertEqual(order.activity_ids, activity)
        self.assertEqual(activity.summary, "Pedir al cliente las fotos o detalles que faltan")
        self.assertEqual(order.activity_state, "today")
        # Al programarla desde el chatter, el plazo sale del tipo: mañana.
        self.assertEqual((activity_type._get_date_deadline() - activity.date_deadline).days, 1)
        activity.with_user(self.agent).action_feedback(feedback="Fotos recibidas por Instagram")
        self.assertFalse(order.activity_ids)
        self.assertIn("Fotos recibidas por Instagram", self._notes(order)[0])
