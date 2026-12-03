"""Cotizador (P1.8–P1.12): productos, motor de precio, medida especial y líneas automáticas."""

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.pegote_art.services.pricing import PricingError, compute_quote

from .common import BASE_PRICES, EXTRA_MONIGOTE_PRICE, FRAME_PRICES, PegoteCase, table_price

SIZES = tuple(BASE_PRICES)


@tagged("post_install", "-at_install", "pegote")
class TestPricing(PegoteCase):
    # --- Productos y tarifas (P1.8) ----------------------------------------------------

    def test_catalog_products(self):
        products = self.env["product.template"].search([("pegote_kind", "!=", False)])
        prices = {(product.pegote_kind, product.pegote_size): product.list_price for product in products}
        self.assertEqual(len(products), 11)
        for size in SIZES:
            with self.subTest(size=size):
                self.assertEqual(prices[("canvas", size)], BASE_PRICES[size])
                self.assertEqual(prices[("frame", size)], FRAME_PRICES[size])
        self.assertEqual(prices[("extra_monigote", False)], EXTRA_MONIGOTE_PRICE)
        self.assertEqual(prices[("canvas", "custom")], 0.0)

    def test_prices_include_vat(self):
        self.assertEqual(self.env.company.account_price_include, "tax_included")
        canvas = self.env.ref("pegote_art.product_canvas_medium")
        self.assertEqual(canvas.taxes_id, self.env.company.account_sale_tax_id)
        self.assertEqual(canvas.taxes_id.amount, 21.0)

    def test_one_active_product_per_piece(self):
        with self.assertRaises(ValidationError):
            self.env["product.template"].create(
                {"name": "Otro Mediano", "pegote_kind": "canvas", "pegote_size": "medium", "list_price": 1}
            )
        with self.assertRaises(ValidationError):
            self.env["product.template"].create({"name": "Lienzo sin tamaño", "pegote_kind": "canvas"})
        with self.assertRaises(ValidationError):
            self.env["product.template"].create(
                {"name": "Monigote con tamaño", "pegote_kind": "extra_monigote", "pegote_size": "small"}
            )

    def test_admin_edits_prices_agent_does_not(self):
        canvas = self.env.ref("pegote_art.product_canvas_small")
        canvas.with_user(self.admin).list_price = 200.0
        self.assertEqual(compute_quote(self.env, "small").total, 200.0)
        with self.assertRaises(AccessError):
            canvas.with_user(self.agent).list_price = 1.0

    # --- Motor de precio (P1.9, P1.12) ---------------------------------------------------

    def test_every_combination_matches_price_table(self):
        for size in SIZES:
            for monigotes in range(1, 7):
                for frame in (False, True):
                    with self.subTest(size=size, monigotes=monigotes, frame=frame):
                        quote = compute_quote(self.env, size, monigotes, frame)
                        self.assertEqual(quote.total, table_price(size, monigotes, frame))
                        self.assertFalse(quote.manual)
                        kinds = [line.kind for line in quote.lines]
                        expected = ["canvas"] + ["extra_monigote"] * (monigotes > 1) + ["frame"] * frame
                        self.assertEqual(kinds, expected)

    def test_examples_from_mockup(self):
        # «Un Mediano con 2 monigotes sale por 265 €, y con marco 300 €» (3c · Asistente).
        self.assertEqual(compute_quote(self.env, "medium", 2).total, 265.0)
        self.assertEqual(compute_quote(self.env, "medium", 2, True).total, 300.0)
        # Grande Plus, 4 monigotes, con marco (3c · Presupuesto, sin envío).
        self.assertEqual(compute_quote(self.env, "large_plus", 4, True).total, 530.0)

    def test_many_monigotes(self):
        self.assertEqual(compute_quote(self.env, "small", 20).total, 190.0 + 19 * 35.0)

    def test_invalid_inputs(self):
        cases = [
            {"size": "huge"},
            {"size": False},
            {"size": None},
            {"size": "medium", "monigotes": 0},
            {"size": "medium", "monigotes": -2},
            {"size": "medium", "monigotes": 2.5},
            {"size": "medium", "monigotes": "3"},
            {"size": "medium", "monigotes": True},
            {"size": "medium", "frame": "sí"},
            {"size": "medium", "frame": 1},
            {"size": "medium", "custom_price": 100.0},
            {"size": "custom", "custom_price": -1},
            {"size": "custom", "custom_price": "100"},
            {"size": "custom", "custom_frame_price": True},
        ]
        for case in cases:
            with self.subTest(**case), self.assertRaises(PricingError):
                compute_quote(self.env, **case)

    def test_missing_product_is_reported(self):
        self.env.ref("pegote_art.product_frame_large").active = False
        with self.assertRaisesRegex(PricingError, "Falta en el catálogo"):
            compute_quote(self.env, "large", 1, True)
        self.assertEqual(compute_quote(self.env, "large").total, 290.0)

    def test_pricelist_is_applied(self):
        pricelist = self.env["product.pricelist"].create(
            {
                "name": "Navidad -10 %",
                "currency_id": self.env.company.currency_id.id,
                "item_ids": [Command.create({"compute_price": "percentage", "percent_price": 10.0})],
            }
        )
        quote = compute_quote(self.env, "medium", 2, True, pricelist=pricelist)
        self.assertAlmostEqual(quote.total, 300.0 * 0.9)

    def test_as_dict_for_the_assistant(self):
        data = compute_quote(self.env, "medium", 2, True).as_dict()
        self.assertEqual(data["total"], 300.0)
        self.assertEqual(data["currency"], "EUR")
        self.assertEqual([line["subtotal"] for line in data["lines"]], [230.0, 35.0, 35.0])
        self.assertEqual(data["lines"][0]["concept"], "Lienzo Mediano 33×24 cm")

    # --- Medida especial (P1.10) -----------------------------------------------------------

    def test_custom_size_needs_a_person(self):
        quote = compute_quote(self.env, "custom", 3, True)
        self.assertTrue(quote.manual)
        self.assertFalse(quote.priced)
        self.assertIsNone(quote.total)
        self.assertEqual(quote.lines[1].subtotal, 2 * EXTRA_MONIGOTE_PRICE)
        priced = compute_quote(self.env, "custom", 3, True, custom_price=410.0, custom_frame_price=50.0)
        self.assertTrue(priced.manual)
        self.assertEqual(priced.total, 410.0 + 70.0 + 50.0)

    def test_custom_order_schedules_one_activity(self):
        order = self._order(user=self.agent, pegote_size="custom")
        activities = self._activities(order, "pegote_art.mail_activity_type_manual_quote")
        self.assertEqual(len(activities), 1)
        self.assertEqual(activities.user_id, self.agent, "El aviso va al comercial del pedido")
        order.write({"pegote_size": "large"})
        order.write({"pegote_size": "custom"})
        self.assertEqual(len(self._activities(order, "pegote_art.mail_activity_type_manual_quote")), 1)
        self.assertTrue(order.pegote_manual_quote)

    def test_order_without_salesperson_notifies_responsible(self):
        order = self._order(pegote_size="custom", user_id=False)
        activities = self._activities(order, "pegote_art.mail_activity_type_manual_quote")
        self.assertEqual(activities.user_id, self.admin)

    def test_standard_size_does_not_notify(self):
        order = self._order(pegote_size="small")
        self.assertFalse(self._activities(order, "pegote_art.mail_activity_type_manual_quote"))
        self.assertFalse(order.pegote_manual_quote)

    def test_custom_order_uses_manual_prices(self):
        order = self._order(pegote_size="custom", pegote_monigote_qty=2, pegote_frame=True)
        self.assertEqual(order.amount_total, EXTRA_MONIGOTE_PRICE)  # lienzo y marco, pendientes
        order.write({"pegote_custom_price": 420.0, "pegote_custom_frame_price": 55.0})
        self.assertEqual(order.amount_total, 420.0 + 35.0 + 55.0)

    def test_custom_order_without_price_cannot_get_payment_link(self):
        week = self._week()
        order = self._order(pegote_size="custom", semana_id=week.id)
        order.pegote_stage = "quote"
        with self.assertRaisesRegex(UserError, "medida especial"):
            order.pegote_stage = "pending_payment"
        order.pegote_custom_price = 400.0
        order.pegote_stage = "pending_payment"
        self.assertTrue(order.pegote_has_reservation)

    # --- Líneas automáticas (P1.11) ------------------------------------------------------

    def _generated(self, order):
        return order.order_line.filtered("pegote_generated")

    def test_order_lines_from_quote(self):
        tematica = self.env.ref("pegote_art.tematica_futbol")
        order = self._order(pegote_size="large", pegote_monigote_qty=3, pegote_frame=True, tematica_id=tematica.id)
        lines = self._generated(order)
        self.assertEqual(lines.mapped("product_uom_qty"), [1, 2, 1])
        self.assertEqual(lines[0].name, f"Lienzo Grande 41×33 cm · {tematica.name} · 1 monigote")
        self.assertEqual(order.amount_total, table_price("large", 3, True))
        self.assertAlmostEqual(order.amount_untaxed, round(table_price("large", 3, True) / 1.21, 2), delta=0.02)

    def test_lines_follow_changes(self):
        order = self._order(pegote_size="small")
        self.assertEqual(order.amount_total, 190.0)
        order.pegote_frame = True
        self.assertEqual(order.amount_total, 220.0)
        order.pegote_monigote_qty = 3
        self.assertEqual(order.amount_total, 290.0)
        order.pegote_size = "medium"
        self.assertEqual(order.amount_total, table_price("medium", 3, True))
        order.pegote_size = False
        self.assertFalse(order.order_line)

    def test_manual_lines_are_kept(self):
        order = self._order()
        shipping = self.env["product.product"].create({"name": "Envío", "list_price": 6.0})
        order.order_line = [Command.create({"product_id": shipping.id})]
        order.pegote_frame = True
        self.assertIn(shipping, order.order_line.product_id)
        self.assertEqual(order.amount_total, 230.0 + 35.0 + 6.0)

    def test_monigote_cards_raise_quantity(self):
        order = self._order(user=self.agent)
        self.assertEqual(order.pegote_monigote_qty, 1)
        self.env["pegote.monigote"].with_user(self.agent).create(
            [{"order_id": order.id, "name": name} for name in ("Papá", "Lucía")]
        )
        self.assertEqual(order.pegote_monigote_qty, 2)
        self.assertEqual(order.amount_total, 265.0)

    def test_order_created_with_cards(self):
        order = self._order(monigote_ids=[Command.create({"name": n}) for n in ("A", "B", "C")])
        self.assertEqual(order.pegote_monigote_qty, 3)
        self.assertEqual(order.amount_total, table_price("medium", 3, False))

    def test_quantity_cannot_be_zero(self):
        order = self._order()
        with self.assertRaises(ValidationError):
            order.pegote_monigote_qty = 0

    def test_confirmed_order_lines_are_frozen(self):
        order = self._order()
        order.action_confirm()
        order.pegote_frame = True
        self.assertEqual(order.amount_total, 230.0)

    def test_agent_builds_the_quote(self):
        order = self._order(user=self.agent, pegote_size="large_plus", pegote_monigote_qty=4, pegote_frame=True)
        self.assertEqual(order.amount_total, 530.0)
        order.with_user(self.agent).action_pegote_update_quote()
        self.assertEqual(len(self._generated(order)), 3)
