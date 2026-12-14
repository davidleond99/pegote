"""Ficha de producción (P2.8): PDF con los datos y las fotos de cada monigote.

El HTML es el contrato del contenido. No se llama a wkhtmltopdf desde este
TransactionCase: el proceso del test retiene la base y la petición de las
fuentes se queda colgada. El PDF se comprueba en el servidor de desarrollo.
"""

import base64
from datetime import date

from lxml import etree
from lxml import html as lxml_html

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

PNG = base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)
PDF = base64.b64encode(b"%PDF-1.4\n%test\n")


@tagged("post_install", "-at_install", "pegote")
class TestProductionSheet(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_p28", groups="pegote_art.group_pegote_agent")
        cls.salesman = new_test_user(cls.env, login="vendedor_p28", groups="sales_team.group_sale_salesman_all_leads")
        cls.portal = new_test_user(cls.env, login="portal_p28", groups="base.group_portal")
        cls.customer = cls.env["res.partner"].create(
            {"name": "Lucía Taller", "street": "C/ Lienzo 3", "phone": "600 111 222", "lang": "es_ES"}
        )
        cls.theme = cls.env.ref("pegote_art.tematica_futbol")
        cls.week = cls.env["pegote.semana"].create({"date_start": date(2031, 1, 6), "capacity": 4})

    def _photo(self, name, datas, mimetype):
        return self.env["ir.attachment"].create({"name": name, "datas": datas, "mimetype": mimetype})

    def _order(self, **values):
        return self.env["sale.order"].create(
            {
                "partner_id": self.customer.id,
                "pegote_size": "medium",
                "tematica_id": self.theme.id,
                "pegote_frame": True,
                "semana_id": self.week.id,
                **values,
            }
        )

    def _html(self, order, user=None):
        report = self.env["ir.actions.report"].with_user(user) if user else self.env["ir.actions.report"]
        html, _ = report._render_qweb_html("pegote_art.report_production_sheet", order.ids)
        return html.decode()

    def test_sheet_lists_order_and_each_monigote(self):
        order = self._order(
            pegote_details="La bici con tres ruedas",
            monigote_ids=[
                Command.create(
                    {
                        "name": "Papá",
                        "hair_color": "Castaño",
                        "hair_type": "Corto",
                        "clothing": "Camiseta del Betis",
                        "accessories": "Gafas",
                        "notes": "Barba de tres días",
                        "photo_ids": [
                            Command.link(self._photo("pelo.png", PNG, "image/png").id),
                            Command.link(self._photo("nota.pdf", PDF, "application/pdf").id),
                        ],
                    }
                ),
                Command.create({"name": "Lucía"}),
            ],
        )
        html = self._html(order, self.agent)
        self.assertIn("Ficha de producción", html)
        self.assertIn(order.name, html)
        self.assertIn("Lucía Taller", html)
        self.assertIn("C/ Lienzo 3", html)
        self.assertIn("600 111 222", html)
        self.assertIn("Mediano (33×24 cm)", html)
        self.assertIn("Fútbol", html)
        self.assertIn("Con marco", html)
        self.assertIn(self.week.name, html)
        self.assertIn("Detalles del cuadro", html)
        self.assertIn("La bici con tres ruedas", html)
        self.assertIn("Monigote 1 · Papá", html)
        self.assertIn("Castaño, Corto", html)
        self.assertIn("Camiseta del Betis", html)
        self.assertIn("Gafas", html)
        self.assertIn("Barba de tres días", html)
        self.assertIn("Monigote 2 · Lucía", html)
        self.assertIn("Sin fotos", html)
        doc = lxml_html.fromstring(html)
        images = doc.xpath("//img[contains(@class, 'pg-prod-photo')]")
        self.assertEqual(len(images), 1)
        self.assertTrue(images[0].get("src", "").startswith("data:image/png"))
        papa = order.monigote_ids.filtered(lambda monigote: monigote.name == "Papá")
        pdf_name = papa._production_sheet_photos()["other"].name
        self.assertIn(pdf_name, html)
        self.assertIn("no se imprime", html)
        self.assertNotIn("data:application/pdf", html)
        self.assertNotIn("Odoo", html)

    def test_empty_order_says_it_has_no_monigotes(self):
        order = self._order()
        html = self._html(order, self.agent)
        self.assertIn("Este encargo todavía no tiene monigotes.", html)
        self.assertIn("Sin marco", self._html(self._order(pegote_frame=False), self.agent))

    def test_only_the_workshop_can_print_it(self):
        order = self._order(monigote_ids=[Command.create({"name": "Papá"})])
        action = self.env.ref("pegote_art.action_report_production_sheet")
        self.assertEqual(action.group_ids, self.env.ref("pegote_art.group_pegote_agent"))
        self.assertEqual(action.binding_model_id.model, "sale.order")
        for user in (self.portal, self.salesman):
            with self.assertRaisesRegex(AccessError, "taller"):
                self._html(order, user)

    def test_button_is_on_the_order_form(self):
        # get_view quita el atributo groups si el usuario puede ver el botón.
        view = self.env.ref("pegote_art.view_order_form_production_sheet")
        self.assertIn('groups="pegote_art.group_pegote_agent"', view.arch)
        for view_id in (None, self.env.ref("pegote_art.view_order_form_pegote").id):
            arch = self.env["sale.order"].with_user(self.agent).get_view(view_id)["arch"]
            self.assertEqual(len(etree.fromstring(arch).xpath("//header/button[@string='Ficha de producción']")), 1)
        hidden = self.env["sale.order"].with_user(self.salesman).get_view()["arch"]
        self.assertFalse(etree.fromstring(hidden).xpath("//header/button[@string='Ficha de producción']"))
