from datetime import date

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged

from odoo.addons.pegote_art.models.sale_order import PEGOTE_STAGE_TRANSITIONS, PEGOTE_STAGES

from .common import TEAM_GROUPS

HAPPY_PATH = ["quote", "pending_payment", "confirmed", "production", "shipped", "done"]


@tagged("post_install", "-at_install", "pegote")
class TestOrderStage(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_p14", groups=TEAM_GROUPS)
        cls.salesman = new_test_user(cls.env, login="vendedor_p14", groups="sales_team.group_sale_salesman")
        cls.customer = cls.env["res.partner"].create({"name": "Cliente P1.4"})
        cls.product = cls.env["product.product"].create({"name": "Pegote Mediano P1.4", "list_price": 230.0})
        # El enlace de pago reserva semana (P1.14): una con sitio de sobra para estos tests.
        cls.week = cls.env["pegote.semana"].create({"date_start": date(2035, 1, 1), "capacity": 1000})

    def _order(self, user=None, **values):
        model = self.env["sale.order"].with_user(user) if user else self.env["sale.order"]
        return model.create(
            {
                "partner_id": self.customer.id,
                "semana_id": self.week.id,
                "order_line": [Command.create({"product_id": self.product.id})],
                **values,
            }
        )

    def _walk(self, order, stages):
        for stage in stages:
            order.pegote_stage = stage

    def _order_at(self, stage):
        """Pedido llevado a `stage` por transiciones válidas."""
        order = self._order()
        if stage == "cancelled":
            order.pegote_stage = "cancelled"
        elif stage != "inquiry":
            self._walk(order, HAPPY_PATH[: HAPPY_PATH.index(stage) + 1])
        self.assertEqual(order.pegote_stage, stage)
        return order

    # --- Camino feliz ----------------------------------------------------------------

    def test_default_stage(self):
        order = self._order()
        self.assertEqual(order.pegote_stage, "inquiry")
        self.assertEqual(order.state, "draft")

    def test_full_lifecycle(self):
        order = self._order(user=self.agent)
        expected_state = {
            "quote": "draft",
            "pending_payment": "draft",
            "confirmed": "sale",
            "production": "sale",
            "shipped": "sale",
            "done": "sale",
        }
        for stage in HAPPY_PATH:
            with self.subTest(stage=stage):
                order.pegote_stage = stage
                self.assertEqual(order.pegote_stage, stage)
                self.assertEqual(order.state, expected_state[stage])

    def test_stage_is_tracked(self):
        order = self._order()
        self.env.flush_all()
        self.env.cr.flush()  # el seguimiento pendiente se escribe al confirmar la transacción
        order.pegote_stage = "quote"
        self.env.flush_all()
        self.env.cr.flush()
        self.assertIn("pegote_stage", order.message_ids.tracking_value_ids.field_id.mapped("name"))

    def test_copy_starts_as_inquiry(self):
        order = self._order_at("production")
        self.assertEqual(order.copy().pegote_stage, "inquiry")

    # --- Transiciones inválidas --------------------------------------------------------

    def test_every_invalid_transition_is_blocked(self):
        stages = [code for code, _label in PEGOTE_STAGES]
        for current in stages:
            for target in set(stages) - PEGOTE_STAGE_TRANSITIONS[current] - {current}:
                with self.subTest(current=current, target=target):
                    order = self._order_at(current)
                    with self.assertRaises(UserError):
                        order.pegote_stage = target
                    self.assertEqual(order.pegote_stage, current)

    def test_every_valid_transition_is_allowed(self):
        for current, targets in PEGOTE_STAGE_TRANSITIONS.items():
            for target in targets:
                with self.subTest(current=current, target=target):
                    order = self._order_at(current)
                    order.pegote_stage = target
                    self.assertEqual(order.pegote_stage, target)

    def test_invalid_transition_message(self):
        order = self._order()
        with self.assertRaisesRegex(UserError, "no puede pasar de «Consulta» a «Producción»"):
            order.with_context(lang="es_ES").pegote_stage = "production"

    def test_same_stage_write_is_allowed(self):
        order = self._order_at("production")
        order.write({"pegote_stage": "production", "note": "Sin cambios de etapa"})
        self.assertEqual(order.pegote_stage, "production")

    def test_batch_write_checks_every_order(self):
        ok = self._order_at("confirmed")
        wrong = self._order()
        with self.assertRaises(UserError):
            (ok | wrong).write({"pegote_stage": "production"})

    # --- Sincronía con el estado estándar del pedido --------------------------------

    def test_standard_confirm_moves_to_confirmed(self):
        """La confirmación por pago (P2) usa action_confirm: la etapa la sigue."""
        order = self._order_at("quote")
        order.action_confirm()
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.pegote_stage, "confirmed")

    def test_confirm_does_not_move_back_later_stages(self):
        order = self._order_at("confirmed")
        order.with_context(pegote_stage_sync=True).pegote_stage = "production"
        order._action_confirm()
        self.assertEqual(order.pegote_stage, "production")

    def test_failed_confirmation_keeps_stage(self):
        order = self._order_at("pending_payment")
        order.order_line = [Command.create({"name": "Línea sin producto", "product_id": False})]
        with self.assertRaises(UserError):
            order.pegote_stage = "confirmed"
        self.assertEqual(order.pegote_stage, "pending_payment")

    def test_cancel_stage_cancels_order(self):
        order = self._order_at("confirmed")
        order.pegote_stage = "cancelled"
        self.assertEqual(order.state, "cancel")

    def test_standard_cancel_moves_to_cancelled(self):
        order = self._order_at("production")
        order.action_cancel()
        self.assertEqual(order.state, "cancel")
        self.assertEqual(order.pegote_stage, "cancelled")

    def test_shipped_and_done_cannot_be_cancelled(self):
        for stage in ("shipped", "done"):
            with self.subTest(stage=stage):
                order = self._order_at(stage)
                with self.assertRaises(UserError):
                    order.action_cancel()
                self.assertEqual(order.state, "sale")
                self.assertEqual(order.pegote_stage, stage)

    def test_reopen_cancelled(self):
        order = self._order_at("cancelled")
        order.pegote_stage = "inquiry"
        self.assertEqual(order.state, "draft")
        cancelled_again = self._order_at("cancelled")
        cancelled_again.action_draft()
        self.assertEqual(cancelled_again.pegote_stage, "inquiry")

    def test_sent_to_draft_keeps_stage(self):
        order = self._order_at("pending_payment")
        order.action_quotation_sent()
        order.action_draft()
        self.assertEqual(order.pegote_stage, "pending_payment")

    # --- Permisos --------------------------------------------------------------------

    def test_salesman_without_pegote_role_cannot_see_other_orders(self):
        order = self._order(user=self.agent)
        with self.assertRaises(AccessError):
            order.with_user(self.salesman).pegote_stage = "quote"
