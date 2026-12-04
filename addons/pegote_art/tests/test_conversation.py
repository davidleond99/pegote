"""Máquina de estados de la conversación (P3.1).

El recorrido es información → disponibilidad → personalización → presupuesto →
pago → confirmación. Adelante, un paso y con los datos de esa fase. Atrás,
hasta que se confirma.
"""

import base64

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.pegote_art.models.sale_order import CONVERSATION_GAP_LABELS, CONVERSATION_PHASES
from odoo.addons.pegote_art.services import conversation

from .common import PegoteCase


@tagged("post_install", "-at_install", "pegote")
class TestConversationPhase(PegoteCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tematica = cls.env["pegote.tematica"].create({"name": "Fútbol P3.1"})
        cls.week = cls._week(capacity=8)

    def _to_availability(self, order=None):
        order = order or self._order(pegote_channel="instagram")
        order.write({"pegote_size": "medium", "tematica_id": self.tematica.id, "conversation_phase": "availability"})
        return order

    def _to_customization(self, order=None, week=None):
        order = self._to_availability(order)
        order.write({"semana_id": (week or self.week).id, "conversation_phase": "customization"})
        return order

    def _filled_monigote(self, order, name):
        photo = (
            self.env["ir.attachment"]
            .with_user(order.env.user)
            .create({"name": f"{name}.png", "datas": base64.b64encode(b"png")})
        )
        return Command.create(
            {
                "name": name,
                "hair_color": "Castaño",
                "hair_type": "Corto",
                "clothing": "Camiseta",
                "photo_ids": [Command.set([photo.id])],
            }
        )

    def _to_quote(self, order=None, monigotes=1):
        order = self._to_customization(order)
        order.write({"monigote_ids": [self._filled_monigote(order, f"Monigote {index}") for index in range(monigotes)]})
        order.write({"pegote_monigotes_confirmed": True, "conversation_phase": "quote"})
        return order

    def _fill_customer(self, order):
        order.partner_invoice_id.write(
            {
                "name": "Lucía Cliente",
                "street": "C/ Ejemplo 12",
                "zip": "28001",
                "city": "Madrid",
                "country_id": self.env.ref("base.es").id,
                "phone": "600000000",
                "vat": "00000000T",
            }
        )

    def _to_payment(self, order=None):
        order = self._to_quote(order)
        self._fill_customer(order)
        order.conversation_phase = "payment"
        return order

    # --- Contrato -----------------------------------------------------------------------

    def test_phases_are_the_client_journey(self):
        self.assertEqual(
            CONVERSATION_PHASES,
            [
                ("information", "Información"),
                ("availability", "Disponibilidad"),
                ("customization", "Personalización"),
                ("quote", "Presupuesto"),
                ("payment", "Pago"),
                ("confirmation", "Confirmación"),
            ],
        )
        self.assertEqual(set(conversation.GAP_CODES), set(CONVERSATION_GAP_LABELS))

    def test_forward_is_one_step_and_confirmation_is_final(self):
        phases = conversation.PHASES
        for index, phase in enumerate(phases):
            allowed = set(phases[: index + 2])
            if phase == "confirmation":
                allowed = {"confirmation"}
            for target in phases:
                with self.subTest(current=phase, target=target):
                    self.assertEqual(conversation.can_move(phase, target), target in allowed)
        self.assertIsNone(conversation.next_phase("confirmation"))

    # --- Recorrido -----------------------------------------------------------------------

    def test_agent_walks_the_journey_until_the_order_is_confirmed(self):
        order = self._to_payment(self._order(user=self.agent, pegote_channel="instagram").with_user(self.agent))
        self.assertEqual(order.conversation_phase, "payment")
        self.assertEqual(order.state, "draft")
        order.pegote_stage = "quote"
        order.pegote_stage = "pending_payment"
        order.pegote_stage = "confirmed"
        order.conversation_phase = "confirmation"
        self.assertEqual(order.conversation_phase, "confirmation")
        self.assertEqual(order.pegote_stage, "confirmed")
        self.assertEqual(order.state, "sale")

    def test_client_can_step_back_before_confirmation(self):
        order = self._to_payment()
        order.conversation_phase = "information"
        self.assertEqual(order.conversation_phase, "information")
        order.conversation_phase = "availability"
        self.assertEqual(order.conversation_phase, "availability")

    def test_confirmed_conversation_does_not_go_back(self):
        order = self._to_payment()
        order.pegote_stage = "quote"
        order.pegote_stage = "pending_payment"
        order.pegote_stage = "confirmed"
        order.conversation_phase = "confirmation"
        with self.assertRaisesRegex(UserError, "ya está confirmada"):
            order.with_context(lang="es_ES").conversation_phase = "payment"
        self.assertEqual(order.conversation_phase, "confirmation")
        self.assertEqual(order.pegote_stage, "confirmed")

    def test_cannot_skip_a_phase_even_with_all_the_data(self):
        order = self._to_quote()
        order.conversation_phase = "availability"
        with self.assertRaisesRegex(UserError, "no puede saltar de «Disponibilidad» a «Pago»"):
            order.with_context(lang="es_ES").conversation_phase = "payment"
        self.assertEqual(order.conversation_phase, "availability")

    def test_create_can_enter_availability_but_not_skip_ahead(self):
        order = self._order(conversation_phase="availability", tematica_id=self.tematica.id)
        self.assertEqual(order.conversation_phase, "availability")
        with self.assertRaisesRegex(UserError, "no puede saltar"):
            self._order(
                conversation_phase="quote",
                tematica_id=self.tematica.id,
                semana_id=self.week.id,
                monigote_ids=[Command.create({"name": "Papá"})],
            )
        skipped = self.env["sale.order"].search(
            [("conversation_phase", "=", "quote"), ("tematica_id", "=", self.tematica.id)]
        )
        self.assertFalse(skipped)

    def test_copy_starts_the_conversation_again(self):
        order = self._to_quote()
        copy = order.copy()
        self.assertEqual(copy.conversation_phase, "information")
        self.assertEqual(order.conversation_phase, "quote")
        self.assertEqual(len(copy.monigote_ids), 1)

    def test_staying_does_not_ask_for_the_data_again(self):
        order = self._to_availability()
        order.write({"conversation_phase": "availability", "tematica_id": False})
        self.assertEqual(order.conversation_phase, "availability")
        self.assertFalse(order.tematica_id)

    # --- Lo que falta en cada fase -------------------------------------------------------

    def test_availability_needs_size_and_a_known_theme(self):
        order = self._order(pegote_size=False)
        with self.assertRaisesRegex(UserError, "falta: el tamaño, una temática del catálogo") as caught:
            order.with_context(lang="es_ES").conversation_phase = "availability"
        self.assertIn("la revisa una persona", str(caught.exception))
        self.assertEqual(order.conversation_phase, "information")

    def test_customization_needs_a_free_week(self):
        order = self._to_availability()
        with self.assertRaisesRegex(UserError, "la semana de entrega"):
            order.with_context(lang="es_ES").conversation_phase = "customization"
        self.assertEqual(order.conversation_phase, "availability")

        blocked = self._week(offset=1, blocked=True)
        order.semana_id = blocked
        with self.assertRaisesRegex(UserError, "no esté bloqueada"):
            order.with_context(lang="es_ES").conversation_phase = "customization"
        self.assertEqual(order.conversation_phase, "availability")

        full = self._week(offset=2, capacity=1)
        holder = self._order(semana_id=full.id)
        holder.pegote_stage = "quote"
        holder.pegote_stage = "pending_payment"
        order.semana_id = full
        with self.assertRaisesRegex(UserError, "un hueco libre"):
            order.with_context(lang="es_ES").conversation_phase = "customization"
        self.assertEqual(order.conversation_phase, "availability")

    def test_own_reservation_keeps_the_week(self):
        week = self._week(offset=3, capacity=1)
        order = self._to_availability()
        order.semana_id = week
        order.pegote_stage = "quote"
        order.pegote_stage = "pending_payment"
        order.conversation_phase = "customization"
        self.assertEqual(order.conversation_phase, "customization")
        self.assertTrue(order.pegote_has_reservation)

    def test_quote_needs_each_monigote_and_the_customers_confirmation(self):
        order = self._to_customization()
        order.pegote_monigote_qty = 2
        with self.assertRaisesRegex(UserError, "la ficha de cada monigote"):
            order.with_context(lang="es_ES").conversation_phase = "quote"
        self.assertEqual(order.conversation_phase, "customization")

        order.write({"monigote_ids": [Command.create({"name": "Papá"}), Command.create({"name": "Mamá"})]})
        with self.assertRaisesRegex(UserError, "el pelo, la ropa y una foto"):
            order.with_context(lang="es_ES").conversation_phase = "quote"
        self.assertEqual(order.conversation_phase, "customization")

        for monigote in order.monigote_ids:
            photo = (
                self.env["ir.attachment"]
                .with_user(order.env.user)
                .create({"name": f"{monigote.name}.png", "datas": base64.b64encode(b"png")})
            )
            monigote.write(
                {
                    "hair_color": "Castaño",
                    "hair_type": "Corto",
                    "clothing": "Camiseta",
                    "photo_ids": [Command.set([photo.id])],
                }
            )
        with self.assertRaisesRegex(UserError, "confirme el resumen"):
            order.with_context(lang="es_ES").conversation_phase = "quote"
        self.assertFalse(order.pegote_monigotes_confirmed)

        order.write({"pegote_monigotes_confirmed": True, "conversation_phase": "quote"})
        self.assertEqual(order.conversation_phase, "quote")
        self.assertEqual(len(order.monigote_ids), 2)

    def test_payment_needs_the_customer_name_address_phone_and_dni(self):
        order = self._to_quote()
        with self.assertRaisesRegex(UserError, "el nombre, la dirección de envío, el teléfono y el DNI"):
            order.with_context(lang="es_ES").conversation_phase = "payment"
        self.assertEqual(order.conversation_phase, "quote")
        self._fill_customer(order)
        order.conversation_phase = "payment"
        self.assertEqual(order.conversation_phase, "payment")

    def test_payment_needs_a_price_and_not_a_payment_link(self):
        order = self._to_quote()
        self._fill_customer(order)
        order.write({"pegote_size": "custom", "pegote_frame": True, "conversation_phase": "quote"})
        with self.assertRaisesRegex(UserError, "el precio del lienzo a medida, el precio del marco a medida"):
            order.with_context(lang="es_ES").conversation_phase = "payment"
        self.assertEqual(order.conversation_phase, "quote")
        order.write(
            {
                "pegote_custom_price": 200.0,
                "pegote_custom_frame_price": 40.0,
                "conversation_phase": "payment",
            }
        )
        self.assertEqual(order.conversation_phase, "payment")
        self.assertEqual(order.state, "draft")

    def test_confirmation_needs_the_order_confirmed(self):
        order = self._to_payment()
        with self.assertRaisesRegex(UserError, "el pedido confirmado"):
            order.with_context(lang="es_ES").conversation_phase = "confirmation"
        self.assertEqual(order.conversation_phase, "payment")
        self.assertEqual(order.state, "draft")
