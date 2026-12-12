from datetime import date
from urllib.parse import urlparse

from odoo import Command
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "pegote")
class TestPortalPresentation(TransactionCase):
    """Textos y estados del portal (maquetas 1b y 1c): salen del pedido, no de la plantilla."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, lang="es_ES"))
        cls.customer = cls.env["res.partner"].create({"name": "Lucía Portal"})
        cls.tematica = cls.env["pegote.tematica"].create({"name": "Playa P0.5"})
        cls.week = cls.env["pegote.semana"].create({"date_start": date(2054, 12, 14)})
        cls.week_across = cls.env["pegote.semana"].create({"date_start": date(2054, 12, 28)})

    def _order(self, stages=(), **values):
        order = self.env["sale.order"].create({"partner_id": self.customer.id, **values})
        for stage in stages:
            # Sin semana no hay reserva que hacer (P1.14): el portal solo mira la etapa.
            sync = stage == "pending_payment" and not order.semana_id
            order.with_context(pegote_stage_sync=sync).write({"pegote_stage": stage})
        return order

    def _confirmed(self, **values):
        return self._order(("quote", "pending_payment", "confirmed"), **values)

    def test_steps_follow_the_stage(self):
        def states(order):
            return [step["state"] for step in order._get_pegote_portal_steps()]

        self.assertEqual(states(self._order()), ["todo"] * 4)
        confirmed = self._confirmed()
        self.assertEqual(states(confirmed), ["done", "current", "todo", "todo"])
        confirmed.write({"pegote_stage": "production"})
        self.assertEqual(states(confirmed), ["done", "done", "current", "todo"])
        confirmed.write({"pegote_stage": "shipped"})
        self.assertEqual(states(confirmed), ["done", "done", "done", "current"])
        confirmed.write({"pegote_stage": "done"})
        self.assertEqual(states(confirmed), ["done"] * 4)
        self.assertEqual(self._order(("cancelled",))._get_pegote_portal_steps(), [])

    def test_headline_with_week(self):
        order = self._confirmed(semana_id=self.week.id)
        headline = order._get_pegote_portal_headline()
        self.assertEqual(headline["title"], "Tu cuadro está confirmado")
        self.assertEqual(headline["text"], "Lo pintamos la semana del 14 al 20 de diciembre.")
        self.assertEqual(self._order(("quote",))._get_pegote_portal_headline()["title"], "Tu presupuesto está listo")

    def test_week_range_across_months(self):
        order = self._order(semana_id=self.week_across.id)
        self.assertEqual(order._get_pegote_week_range(), "del 28 de diciembre al 3 de enero")
        self.assertEqual(order._get_pegote_week_range(short=True), "28 dic – 3 ene")
        self.assertEqual(self._order(semana_id=self.week.id)._get_pegote_week_range(short=True), "14 – 20 dic")
        self.assertEqual(order._get_pegote_week_number(), "Semana 53")

    def test_piece_summary_and_stage_tag(self):
        order = self._confirmed(
            pegote_size="medium",
            tematica_id=self.tematica.id,
            pegote_frame=True,
            monigote_ids=[Command.create({"name": "Papá"}), Command.create({"name": "Lucía"})],
        )
        self.assertEqual(order._get_pegote_piece_summary(), "Mediano (33×24 cm) · Playa P0.5 · 2 monigotes · con marco")
        self.assertEqual(order._get_pegote_monigote_names(), "Papá, Lucía")
        self.assertEqual(order._get_pegote_portal_stage(), {"label": "Confirmado", "tone": "ok"})
        self.assertEqual(
            order._get_pegote_portal_card(),
            {"title": "Playa P0.5 · Mediano con marco", "details": "33×24 cm · Papá y Lucía"},
        )
        pending = self._order(("quote", "pending_payment"), monigote_ids=[Command.create({"name": "Ana"})])
        self.assertEqual(pending._get_pegote_portal_stage()["tone"], "pay")
        self.assertEqual(pending._get_pegote_portal_card(), {"title": pending.name, "details": "Ana"})
        self.assertEqual(self._order()._get_pegote_piece_summary(), "")
        done = self._confirmed()
        for stage in ("production", "shipped", "done"):
            done.write({"pegote_stage": stage})
        self.assertEqual(done._get_pegote_portal_stage(), {"label": "Entregado", "tone": "neutral"})

    def test_home_summary(self):
        current = self._confirmed(semana_id=self.week.id)
        quote = self._order(("quote",))
        quote.order_line = [
            Command.create({"name": "Lienzo", "price_unit": 100.0, "product_uom_qty": 1, "tax_ids": []})
        ]
        summary = self.env["sale.order"]._get_pegote_portal_summary(current | quote)
        self.assertEqual(summary["current"], current)
        self.assertEqual(summary["previous"], quote)
        self.assertEqual(summary["current_note"], "Confirmado · entrega semana 51")
        self.assertEqual(summary["delivery"], "14 – 20 dic")
        self.assertEqual(summary["pending_amount"], quote.amount_total)
        self.assertEqual(summary["pending_note"], "1 por pagar")
        self.assertEqual(self.env["sale.order"]._get_pegote_portal_summary(current)["pending_note"], "Todo al día")


@tagged("post_install", "-at_install", "pegote")
class TestPortalPages(HttpCase):
    """El cliente no tiene cuenta (2026-12-10): abre su pedido (1c) con el enlace con token.

    La ausencia de «Odoo» en estas páginas la comprueba test_marca_blanca (pegote_brand).
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.customer = cls.env["res.partner"].create({"name": "Lucía Portal", "lang": "es_ES"})
        cls.team = new_test_user(cls.env, login="equipo_portal_p05", groups="base.group_user")
        cls.tematica = cls.env["pegote.tematica"].create({"name": "Playa P0.5"})
        cls.week = cls.env["pegote.semana"].create({"date_start": date(2054, 12, 14)})
        cls.product = cls.env["product.product"].create({"name": "Lienzo Mediano", "list_price": 230.0})
        cls.order = cls.env["sale.order"].create(
            {
                "partner_id": cls.customer.id,
                "pegote_size": "medium",
                "tematica_id": cls.tematica.id,
                "semana_id": cls.week.id,
                "pegote_frame": True,
                "monigote_ids": [Command.create({"name": "Papá"}), Command.create({"name": "Lucía"})],
                "order_line": [Command.create({"product_id": cls.product.id, "product_uom_qty": 1})],
            }
        )
        for stage in ("quote", "pending_payment", "confirmed"):
            cls.order.write({"pegote_stage": stage})

    def setUp(self):
        super().setUp()
        self.authenticate(None, None, session_extra={"context": {"lang": "es_ES"}})

    def test_order_page_by_link(self):
        url = self.order.get_portal_url()
        self.assertIn("access_token=", url)
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        page = response.text
        self.assertIn("Tu cuadro está confirmado", page)
        self.assertIn("33×24 cm · Papá y Lucía", page)
        self.assertIn("Lo pintamos la semana del 14 al 20 de diciembre.", page)
        self.assertIn('class="pg-step pg-step-current"', page)
        self.assertIn('aria-current="step"', page)
        self.assertIn("Escríbenos por Instagram", page)
        self.assertNotIn("Pedido de venta -", page)
        # Sin cuenta: ni migas hacia «Mis pedidos» ni «Iniciar sesión».
        self.assertNotIn("o_portal_submenu", page)
        self.assertNotIn('href="/web/login', page)

    def test_order_page_only_has_the_mockup_blocks(self):
        """3b · Pedido: una columna con el cuadro, los pasos y las acciones. Nada del pedido
        estándar del portal: lateral, «Su contacto», datos de venta, direcciones, últimas
        facturas, líneas con totales ni historial de mensajes."""
        page = self.url_open(self.order.get_portal_url()).text
        self.assertIn('class="col-12 pg-order-page"', page)
        for block in (
            "o_portal_sidebar_content",
            "bs-sidenav",
            'id="sale_info"',
            'id="customer_info"',
            'id="sale_invoices"',
            'id="details"',
            'id="sales_order_table"',
            'id="sale_order_communication"',
            "o_portal_chatter",
        ):
            with self.subTest(block=block):
                self.assertNotIn(block, page)

    def test_no_customer_pages_without_session(self):
        for url in ("/my", "/my/orders", "/my/quotes", "/my/invoices", "/my/account", "/my/security"):
            with self.subTest(url=url):
                response = self.url_open(url)
                self.assertEqual(urlparse(response.url).path, "/equipo", url)

    def test_my_takes_team_to_backoffice(self):
        self.authenticate("equipo_portal_p05", "equipo_portal_p05")
        response = self.url_open("/my", allow_redirects=False)
        self.assertEqual(urlparse(response.headers["Location"]).path, "/odoo")
