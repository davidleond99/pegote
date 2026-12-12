"""Cobro con Stripe (P2.1–P2.4, tests de P2.6).

Sin red: los eventos de Stripe se simulan contra ``/payment/stripe/webhook`` con
la firma parcheada, como en los tests de ``payment_stripe``. Después se lanza el
post-proceso que en producción hace el cron o la página de estado del pago.
"""

import json
from unittest.mock import patch

from odoo import Command
from odoo.tests import HttpCase, JsonRpcException, tagged
from odoo.tools import html2plaintext, mute_logger

from odoo.addons.payment import utils as payment_utils
from odoo.addons.payment_stripe.controllers.main import StripeController
from odoo.addons.pegote_art.services import capacity, payment, stripe_setup

from .common import PegoteCase

VERIFY_SIGNATURE = "odoo.addons.payment_stripe.controllers.main.StripeController._verify_signature"
TEST_KEYS = {"secret": "sk_test_pegote", "publishable": "pk_test_pegote", "webhook": "whsec_pegote"}


@tagged("post_install", "-at_install", "pegote")
class TestStripeSetup(PegoteCase):
    def test_test_keys_enable_stripe_with_card_only(self):
        self.assertTrue(stripe_setup.configure(self.env, TEST_KEYS))
        provider = self.env.ref("payment.payment_provider_stripe")
        card = self.env.ref("payment.payment_method_card")
        self.assertEqual(provider.state, "test")
        self.assertTrue(provider.is_published)
        self.assertEqual(provider.payment_method_ids, card)
        self.assertTrue(card.active)
        self.assertFalse(provider.allow_tokenization)
        self.assertEqual(provider.stripe_webhook_secret, "whsec_pegote")
        self.assertEqual(provider.journal_id.type, "bank")

    def test_missing_or_live_keys_leave_stripe_untouched(self):
        provider = self.env.ref("payment.payment_provider_stripe")
        provider.state = "disabled"
        self.assertFalse(stripe_setup.configure(self.env, {"secret": "", "publishable": "", "webhook": ""}))
        live = {"secret": "sk_live_x", "publishable": "pk_live_x", "webhook": ""}
        self.assertFalse(stripe_setup.configure(self.env, live))
        self.assertEqual(provider.state, "disabled")
        self.assertEqual(
            stripe_setup.keys_from_env({stripe_setup.SECRET_ENV: " rk_test_x "})["secret"],
            "rk_test_x",
        )


@tagged("post_install", "-at_install", "pegote")
class TestStripePayments(PegoteCase, HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        stripe_setup.configure(cls.env, TEST_KEYS)
        cls.stripe = cls.env.ref("payment.payment_provider_stripe")
        cls.card = cls.env.ref("payment.payment_method_card")
        cls.env["pegote.prompt"]._current().handoff_payment = True
        cls.customer.name = "Lucía Gómez"

    def setUp(self):
        super().setUp()
        # El cliente no tiene cuenta: sesión pública (y con ella la BD de los tests).
        self.authenticate(None, None, session_extra={"context": {"lang": "es_ES"}})
        self.week = self._week(capacity=2)
        self.order = self._order(semana_id=self.week.id)
        self.conversation = self.env["pegote.conversacion"].create({"name": "Lucía", "order_id": self.order.id})

    # --- Ayudas -----------------------------------------------------------------------

    def _tx(self, order, **values):
        reference = self.env["payment.transaction"]._compute_reference("stripe", prefix=order.name)
        return (
            self.env["payment.transaction"]
            .sudo()
            .create(
                {
                    "provider_id": self.stripe.id,
                    "payment_method_id": self.card.id,
                    "amount": order.amount_total,
                    "currency_id": order.currency_id.id,
                    "partner_id": order.partner_id.id,
                    "operation": "online_direct",
                    "reference": reference,
                    "sale_order_ids": [Command.set(order.ids)],
                    **values,
                }
            )
        )

    def _minor(self, tx, amount=None):
        return payment_utils.to_minor_currency_units(tx.amount if amount is None else amount, tx.currency_id)

    def _event(self, event_type, stripe_object):
        """Evento de Stripe al webhook (firma parcheada) y post-proceso, como el cron."""
        with patch(VERIFY_SIGNATURE), mute_logger("odoo.addons.payment_stripe.controllers.main"):
            response = self.url_open(
                StripeController._webhook_url,
                data=json.dumps({"type": event_type, "data": {"object": stripe_object}}),
                headers={"Content-Type": "application/json"},
            )
        self.assertEqual(response.status_code, 200)
        self.env.invalidate_all()

    def _intent_event(self, tx, event_type, status, **extra):
        self._event(
            event_type,
            {
                "id": f"pi_pegote_{tx.id}",
                "description": tx.reference,
                "status": status,
                "amount": self._minor(tx),
                "currency": tx.currency_id.name.lower(),
                "payment_method": "pm_card_visa",
                **extra,
            },
        )
        tx._post_process()

    def _pay(self, tx):
        self._intent_event(tx, "payment_intent.succeeded", "succeeded")
        self.assertEqual(tx.state, "done")

    def _refund(self, tx, amount):
        refund = {
            "id": f"re_pegote_{tx.id}_{int(amount * 100)}",
            "object": "refund",
            "amount": self._minor(tx, amount),
            "currency": tx.currency_id.name.lower(),
            "status": "succeeded",
            "charge": f"ch_pegote_{tx.id}",
            "payment_intent": tx.provider_reference,
        }
        self._event(
            "charge.refunded",
            {
                "id": f"ch_pegote_{tx.id}",
                "object": "charge",
                "description": tx.reference,
                "captured": True,
                "refunds": {"object": "list", "data": [refund], "has_more": False},
                "status": "succeeded",
                "amount": self._minor(tx),
                "currency": tx.currency_id.name.lower(),
            },
        )
        refund_tx = tx.child_transaction_ids.filtered(lambda child: child.provider_reference == refund["id"])
        self.assertEqual(refund_tx.state, "done")
        refund_tx._post_process()
        return refund_tx

    def _assistant_messages(self):
        return self.conversation.message_ids.filtered(lambda message: message.role == "assistant")

    # --- P2.2 · Enlace de pago ---------------------------------------------------------

    def test_payment_link_reserves_the_week_and_shows_the_card_form(self):
        self.order.action_pegote_payment_link()
        self.assertEqual(self.order.pegote_stage, "pending_payment")
        self.assertTrue(self.order.pegote_has_reservation)
        self.assertTrue(self.order.require_payment)
        self.assertEqual(self.order.prepayment_percent, 1.0)
        self.assertFalse(self.order._has_to_be_signed())
        self.assertTrue(self.order._has_to_be_paid())
        url = self.order.pegote_payment_url
        self.assertIn(f"/my/orders/{self.order.id}?access_token={self.order.access_token}", url)
        page = self.url_open(url[len(self.order.get_base_url()) :]).text
        self.assertIn('id="pegote_payment"', page)
        self.assertIn("o_payment_form", page)
        self.assertIn("Pagar", page)
        self.assertIn("está reservada hasta el", page)
        self.assertIn("Pago seguro. Confirmamos tu pedido al momento.", page)
        self.assertNotIn('id="modalaccept"', page, "El pago va en la página, no en el modal de Odoo.")
        self.assertEqual(page.count('name="o_payment_submit_button"'), 1, "Un solo formulario de pago.")

    def test_quote_without_link_cannot_be_accepted_or_paid(self):
        self.order.pegote_stage = "quote"
        self.assertFalse(self.order._has_to_be_signed(), "Sin «Aceptar y firmar»: solo se confirma pagando.")
        self.assertFalse(self.order._has_to_be_paid())
        page = self.url_open(self.order.get_portal_url()).text
        self.assertNotIn('id="pegote_payment"', page)

    # --- P2.3 · Pago confirmado ---------------------------------------------------------

    def test_payment_confirms_the_order_occupies_the_week_and_tells_the_customer(self):
        self.order.action_pegote_payment_link()
        free_before = capacity.free_count(self.week)
        tx = self._tx(self.order)
        self._pay(tx)
        self.assertEqual(self.order.state, "sale")
        self.assertEqual(self.order.pegote_stage, "confirmed")
        self.assertFalse(self.order.pegote_reserved_until)
        self.assertFalse(self.order.pegote_week_conflict)
        self.assertEqual(capacity.free_count(self.week), free_before, "El hueco reservado pasa a ocupado.")
        message = self._assistant_messages()
        self.assertEqual(len(message), 1)
        self.assertEqual(message.body, payment.confirmation_text(self.order))
        self.assertIn("¡Gracias, Lucía!", message.body)
        self.assertIn(self.order._get_pegote_week_range(), message.body)

    # --- P2.4 · Casos de pago -----------------------------------------------------------

    def test_declined_payment_keeps_the_reservation_and_hands_off(self):
        self.order.action_pegote_payment_link()
        tx = self._tx(self.order)
        self._intent_event(
            tx,
            "payment_intent.payment_failed",
            "requires_payment_method",
            last_payment_error={"message": "Your card was declined."},
        )
        self.assertEqual(tx.state, "error")
        self.assertEqual(self.order.pegote_stage, "pending_payment")
        self.assertTrue(self.order.pegote_has_reservation)
        self.assertTrue(self.order._has_to_be_paid(), "Puede volver a intentarlo con el mismo enlace.")
        self.assertTrue(self.conversation.handed_off)
        self.assertIn("Falla un pago", self.conversation.handoff_reason)
        self.assertEqual(len(self._activities(self.order, "pegote_art.mail_activity_type_handoff")), 1)
        self.assertFalse(self._assistant_messages())

    def test_expired_link_does_not_charge(self):
        self.order.action_pegote_payment_link()
        self._expire(self.order)
        self.env["sale.order"]._cron_pegote_release_reservations()
        self.assertEqual(self.order.pegote_stage, "quote")
        self.assertTrue(self.order.pegote_link_expired)
        self.assertFalse(self.order._has_to_be_paid())
        self.assertFalse(self.order.pegote_payment_url)
        page = self.url_open(self.order.get_portal_url()).text
        self.assertIn("Tu enlace de pago ha caducado", page)
        self.assertNotIn('id="pegote_payment"', page)
        with self.assertRaises(JsonRpcException), mute_logger("odoo.http"):
            self.make_jsonrpc_request(
                f"/my/orders/{self.order.id}/transaction",
                {
                    "access_token": self.order.access_token,
                    "provider_id": self.stripe.id,
                    "payment_method_id": self.card.id,
                    "token_id": None,
                    "amount": self.order.amount_total,
                    "flow": "direct",
                    "tokenization_requested": False,
                    "landing_route": self.order.get_portal_url(),
                },
            )
        self.assertFalse(self.order.transaction_ids)
        # Un enlace nuevo vuelve a reservar.
        self.order.action_pegote_payment_link()
        self.assertTrue(self.order._has_to_be_paid())
        self.assertFalse(self.order.pegote_link_expired)

    def test_late_payment_on_a_full_week_is_confirmed_and_flagged(self):
        self.week.capacity = 1
        self.order.action_pegote_payment_link()
        tx = self._tx(self.order)  # El cliente empezó a pagar con el enlace vigente.
        self._expire(self.order)
        self.env["sale.order"]._cron_pegote_release_reservations()
        other = self._order(semana_id=self.week.id)
        other.action_pegote_payment_link()
        self._pay(tx)
        self.assertEqual(self.order.pegote_stage, "confirmed", "Un pago hecho no se rechaza nunca.")
        self.assertTrue(self.order.pegote_week_conflict)
        self.assertEqual(self._assistant_messages().body, payment.confirmation_text(self.order))
        self.assertIn("una persona del equipo te escribe", self._assistant_messages().body)

    def test_duplicate_payment_is_flagged_for_a_refund(self):
        self.order.action_pegote_payment_link()
        first, second = self._tx(self.order), self._tx(self.order)
        self._pay(first)
        self._pay(second)
        self.assertEqual(self.order.pegote_stage, "confirmed")
        self.assertEqual(len(self._assistant_messages()), 1, "El cliente recibe una sola confirmación.")
        self.assertEqual(len(self._activities(self.order, "pegote_art.mail_activity_type_payment_review")), 1)

    def test_full_refund_cancels_the_order_and_frees_the_week(self):
        self.order.action_pegote_payment_link()
        tx = self._tx(self.order)
        self._pay(tx)
        free_paid = capacity.free_count(self.week)
        self._refund(tx, tx.amount)
        self.assertEqual(self.order.state, "cancel")
        self.assertEqual(self.order.pegote_stage, "cancelled")
        self.assertEqual(capacity.free_count(self.week), free_paid + 1)

    def test_partial_refund_keeps_the_order(self):
        self.order.action_pegote_payment_link()
        tx = self._tx(self.order)
        self._pay(tx)
        self._refund(tx, 10.0)
        self.assertEqual(self.order.pegote_stage, "confirmed")
        self.assertEqual(len(self._activities(self.order, "pegote_art.mail_activity_type_payment_review")), 1)

    def test_refund_of_a_shipped_order_does_not_cancel_it(self):
        self.order.action_pegote_payment_link()
        tx = self._tx(self.order)
        self._pay(tx)
        self.order.pegote_stage = "production"
        self.order.pegote_stage = "shipped"
        self._refund(tx, tx.amount)
        self.assertEqual(self.order.pegote_stage, "shipped")
        self.assertEqual(len(self._activities(self.order, "pegote_art.mail_activity_type_payment_review")), 1)

    def test_confirmation_text_without_week(self):
        order = self._order()
        self.assertEqual(
            payment.confirmation_text(order),
            "¡Gracias, Lucía! Hemos recibido el pago y tu cuadro está confirmado. "
            "Te escribimos cuando salga del taller.",
        )

    def test_confirmation_email_follows_the_taller_mockup(self):
        """3b · Correo: el pedido confirmado al pagar usa la plantilla de Pegote, sin Odoo."""
        self.order.action_pegote_payment_link()
        self.assertEqual(
            self.order._get_confirmation_template(),
            self.env.ref("pegote_art.mail_template_order_confirmed"),
        )
        self._pay(self._tx(self.order))
        mail = self.order.message_ids.filtered(lambda message: "confirmado" in (message.subject or ""))
        self.assertEqual(len(mail), 1)
        self.assertEqual(mail.subject, f"Tu cuadro está confirmado · Pedido {self.order.name}")
        values = self.order._get_pegote_mail_values()
        self.assertEqual(values["greeting"], "¡Gracias, Lucía!")
        self.assertIn("Hemos recibido el pago.", values["text"])
        self.assertIn(self.order._get_pegote_week_range(), values["text"])
        for text in (
            values["greeting"],
            values["title"],
            values["total"],
            *(line["label"] for line in values["lines"]),
        ):
            self.assertIn(text, html2plaintext(mail.body))
        self.assertNotIn("Odoo", mail.body)
