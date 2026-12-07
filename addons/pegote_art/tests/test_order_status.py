"""Estado del pedido por mensaje (P3.8).

El cliente pregunta cómo va su encargo y el asistente le dice la etapa y el
siguiente paso, con la semana que tiene el pedido. Si la conversación no tiene
pedido, se usa el que el cliente tiene en curso. No llama al modelo, no
inventa fechas ni cita un precio.
"""

from odoo.tests import tagged

from odoo.addons.pegote_art.services import engine, status, tools
from odoo.addons.pegote_art.services.prompt import system_prompt

from .common import PegoteCase


@tagged("post_install", "-at_install", "pegote")
class TestOrderStatus(PegoteCase):
    def _conversation(self, **values):
        return self.env["pegote.conversacion"].with_user(self.agent).create({"name": "Cliente", **values})

    def _status(self, conversation):
        return tools.call(conversation.env, "estado_pedido", {}, conversation)

    def _assert_clean(self, message):
        self.assertNotIn("Odoo", message)
        self.assertNotIn("€", message)
        self.assertNotIn("euro", message.lower())

    def test_each_stage_says_where_it_is_and_what_comes_next(self):
        week = self._week(capacity=2)
        order = self._order(semana_id=week.id, pegote_monigote_qty=1)
        conversation = self._conversation(partner_id=self.customer.id, order_id=order.id)
        week_range = order._get_pegote_week_range()
        self.assertTrue(week_range)

        expected = [
            ("inquiry", ["Estamos preparando tu presupuesto.", "te paso el presupuesto"], False),
            ("quote", ["Tu presupuesto está listo.", "el siguiente paso es el pago"], False),
            ("pending_payment", ["Falta el pago para reservar tu semana.", "En cuanto se reciba el pago"], True),
            ("confirmed", ["Tu cuadro está confirmado.", "te avisamos del envío"], True),
            ("production", ["Estamos pintando tu cuadro.", "Cuando salga del taller"], False),
            ("shipped", ["Tu cuadro va de camino.", "seguimiento del envío"], False),
            ("done", ["Tu cuadro ya está en casa.", "empezamos uno nuevo"], False),
        ]
        for stage, fragments, shows_week in expected:
            with self.subTest(stage=stage):
                if order.pegote_stage != stage:
                    order.pegote_stage = stage
                result = self._status(conversation)
                self.assertTrue(result["ok"])
                self.assertEqual(result["stage"], stage)
                for fragment in fragments:
                    self.assertIn(fragment, result["message"])
                self.assertEqual(week_range in result["message"], shows_week)
                self._assert_clean(result["message"])
        self.assertEqual(engine.reply(conversation), engine.PENDING_REPLY)

    def test_no_week_and_cancelled_orders_do_not_invent_a_date(self):
        order = self._order()
        conversation = self._conversation(order_id=order.id)
        order.with_context(pegote_stage_sync=True).pegote_stage = "pending_payment"
        message = self._status(conversation)["message"]
        self.assertIn("reservamos tu semana", message)
        self.assertNotIn("semana del", message)

        order.with_context(pegote_stage_sync=True).pegote_stage = "cancelled"
        message = self._status(conversation)["message"]
        self.assertIn("Este pedido está cancelado.", message)
        self.assertIn("Escríbenos si quieres retomarlo.", message)
        self._assert_clean(message)

    def test_without_order_uses_the_customers_current_one(self):
        delivered = self._order()
        delivered.with_context(pegote_stage_sync=True).pegote_stage = "done"
        current = self._order(semana_id=self._week(offset=1).id)
        current.with_context(pegote_stage_sync=True).pegote_stage = "production"
        stranger = self.env["res.partner"].create({"name": "Otra persona"})
        self.env["sale.order"].create({"partner_id": stranger.id, "pegote_size": "small"})

        conversation = self._conversation(partner_id=self.customer.id)
        result = self._status(conversation)
        self.assertEqual(result["order_id"], current.id)
        self.assertIn("Estamos pintando tu cuadro.", result["message"])
        self.assertFalse(conversation.order_id, "Preguntar el estado no ata el pedido a la conversación.")

        # Sin ninguno abierto, el último del cliente; nunca el de otra persona.
        current.with_context(pegote_stage_sync=True).pegote_stage = "cancelled"
        self.assertEqual(status.find_order(conversation), current)
        self.assertIn("Este pedido está cancelado.", self._status(conversation)["message"])

    def test_unknown_customer_gets_no_order(self):
        result = self._status(self._conversation())
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "no_order")
        self.assertEqual(result["message"], status.NO_ORDER)

        newcomer = self.env["res.partner"].create({"name": "Sin pedidos"})
        self.assertEqual(self._status(self._conversation(partner_id=newcomer.id))["error"], "no_order")

    def test_prompt_sends_status_questions_to_the_tool(self):
        body = system_prompt(self.env)
        self.assertIn("estado_pedido", body)
        self.assertIn("cómo va su pedido", body)
        self.assertNotIn("Odoo", body)
        self.assertNotIn("€", body)
