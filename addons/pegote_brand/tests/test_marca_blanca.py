"""Marca blanca: nada de lo que ve el cliente final menciona a Odoo.

Cada pantalla, correo o PDF nuevo para el cliente se añade aquí (regla permanente 1).
"""

import base64
import io
import re

from lxml import html as lxml_html

from odoo import Command
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools.pdf import PdfReader

from odoo.addons.mail.tests.common import MockEmail
from odoo.addons.payment import utils as payment_utils

ODOO_RE = re.compile(r"odoo", re.IGNORECASE)
# Atributos que el cliente puede ver o seguir (texto alternativo, enlaces, imágenes, metadatos).
VISIBLE_ATTRS = ("alt", "title", "href", "src", "content", "placeholder", "aria-label")


def odoo_mentions(markup):
    """Devuelve las menciones a Odoo visibles en un HTML (texto y atributos visibles)."""
    if isinstance(markup, bytes):
        markup = markup.decode()
    if not markup or not markup.strip():
        return []
    doc = lxml_html.fromstring(markup)
    for node in doc.xpath("//script|//style"):
        node.drop_tree()
    found = []
    for node in doc.iter():
        if not isinstance(node.tag, str):
            continue  # comentarios e instrucciones de proceso
        for text in (node.text, node.tail):
            if text and ODOO_RE.search(text):
                found.append(text.strip()[:120])
        for attr in VISIBLE_ATTRS:
            value = node.get(attr)
            if value and ODOO_RE.search(value):
                found.append(f"<{node.tag} {attr}={value[:120]!r}>")
    return found


@tagged("post_install", "-at_install", "pegote", "marca_blanca")
class TestMarcaBlanca(HttpCase, MockEmail):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # El cliente no tiene cuenta (decisión del 2026-12-10): es un contacto sin usuario.
        cls.customer = cls.env["res.partner"].create(
            {"name": "Cliente Pegote", "email": "cliente@example.com", "lang": "es_ES"}
        )
        cls.agent = new_test_user(
            cls.env,
            login="agente_pegote",
            groups="base.group_user,sales_team.group_sale_salesman_all_leads",
            name="Agente Pegote",
            email="agente@example.com",
        )
        cls.product = cls.env["product.product"].create({"name": "Pegote Mediano", "list_price": 230.0})
        cls.order = cls.env["sale.order"].create(
            {
                "partner_id": cls.customer.id,
                "order_line": [(0, 0, {"product_id": cls.product.id, "product_uom_qty": 1})],
            }
        )
        cls.invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.customer.id,
                "invoice_line_ids": [(0, 0, {"product_id": cls.product.id, "quantity": 1, "price_unit": 230.0})],
            }
        )
        cls.invoice.action_post()
        cls.provider = cls._create_test_payment_provider()

    @classmethod
    def _create_test_payment_provider(cls):
        """Proveedor de pago genérico en modo pruebas (Stripe se configura en P2.1)."""
        method = cls.env.ref("payment.payment_method_unknown")
        provider = cls.env["payment.provider"].create(
            {
                "name": "Tarjeta (pruebas)",
                "code": "none",
                "state": "test",
                "is_published": True,
                "payment_method_ids": [Command.set(method.ids)],
                "available_currency_ids": [Command.set(cls.env.company.currency_id.ids)],
            }
        )
        method.active = True  # solo se puede activar con un proveedor que lo soporte
        return provider

    def setUp(self):
        super().setUp()
        # Sesión anónima ligada a la BD de test y en español (idioma del cliente final).
        self.authenticate(None, None, session_extra={"context": {"lang": "es_ES"}})

    def assertNoOdoo(self, markup, where):
        mentions = odoo_mentions(markup)
        self.assertFalse(mentions, f"'Odoo' visible en {where}: {mentions}")

    def get_page(self, url):
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200, url)
        return response.text

    # --- Páginas web -------------------------------------------------------------------

    def test_login_page(self):
        page = self.get_page("/equipo")
        self.assertNoOdoo(page, "/equipo")
        self.assertIn("<title>Pegote Art</title>", page)
        self.assertIn("/pegote_brand/static/img/favicon.ico", page)
        # Sistema Taller (3b · Login): foto, sello con «pegote» y formulario del equipo.
        self.assertIn('class="pg-login"', page)
        self.assertIn('class="pg-sello"', page)
        self.assertIn("/pegote_brand/static/img/obras/escalada.png", page)
        self.assertIn("Entra al taller", page)

    def test_reset_password_page(self):
        page = self.get_page("/web/reset_password")
        self.assertNoOdoo(page, "/web/reset_password")
        self.assertIn("Recupera tu contraseña", page)

    def test_quotation_portal_page(self):
        url = self.order.get_portal_url()
        page = self.get_page(url)
        self.assertNoOdoo(page, url)
        self.assertNotIn("portal_connect_software", page)
        # Rediseño del portal: migas con el vocabulario de Pegote y nada del de ventas.
        self.assertNotIn("Pedido de venta", page)
        self.assertNotIn("Sales Order", page)
        # Sistema Taller (3b): sello y pie de Pegote.
        self.assertIn('class="pg-sello"', page)
        self.assertIn("Cuadros pintados a mano y personalizados", page)
        # Sin cuenta del cliente: ni migas hacia «Mis pedidos» ni «Iniciar sesión».
        self.assertNotIn('href="/my/home"', page)
        self.assertNotIn('href="/my/orders"', page)
        self.assertNotIn('href="/web/login', page)

    def test_neutral_avatar(self):
        """Avatar por defecto con inicial sobre Arena, sin el color aleatorio de Odoo."""
        svg = base64.b64decode(self.customer._avatar_generate_svg()).decode()
        self.assertIn('fill="#ebe2d6"', svg)
        self.assertNotIn("hsl(", svg)

    def test_invoice_portal_page(self):
        url = self.invoice.get_portal_url()
        self.assertNoOdoo(self.get_page(url), url)

    def test_error_page(self):
        response = self.url_open("/pegote-pagina-que-no-existe")
        self.assertEqual(response.status_code, 404)
        self.assertNoOdoo(response.text, "página 404")

    # --- Correos -----------------------------------------------------------------------

    def _sent_bodies(self):
        """Correos pendientes (mail.mail) y ya enviados (capturados por el mock)."""
        pending = [(mail.subject, mail.body_html) for mail in self._new_mails.exists()]
        sent = [(mail["subject"], mail["body"]) for mail in self._mails]
        return pending + sent

    def test_emails_with_layouts(self):
        with self.mock_mail_gateway():
            for layout in (
                "mail.mail_notification_layout",
                "mail.mail_notification_light",
                "mail.mail_notification_layout_with_responsible_signature",
            ):
                self.order.with_user(self.agent).with_context(
                    email_notification_force_footer=True,
                ).message_post(
                    body="Tu presupuesto",
                    partner_ids=self.customer.ids,
                    email_layout_xmlid=layout,
                    message_type="comment",
                    subtype_xmlid="mail.mt_comment",
                )
        self.assertEqual(len(self._new_mails), 3)
        for subject, body in self._sent_bodies():
            self.assertNoOdoo(body, f"correo «{subject}»")
            self.assertIn('id="pegote_mail_header"', body, f"cabecera de Pegote en el correo «{subject}»")
            self.assertIn("/pegote_brand/static/img/logo.png", body, f"sello en el correo «{subject}»")
            self.assertIn("tu hobby, en lienzo.", body, f"pie de Pegote en el correo «{subject}»")

    def test_email_layouts_keep_unfollow_link(self):
        for xmlid in ("mail.mail_notification_layout", "mail.mail_notification_light"):
            arch = self.env.ref(xmlid).get_combined_arch()
            self.assertIn('id="mail_unfollow"', arch, f"{xmlid}: se conserva el enlace de baja")
            self.assertIn('id="pegote_mail_footer"', arch, xmlid)
            self.assertNotIn("odoo.com", arch, xmlid)

    def test_quotation_and_invoice_emails(self):
        with self.mock_mail_gateway():
            self.order.with_user(self.agent).with_context(
                email_notification_allow_footer=True
            ).message_post_with_source(
                self.env.ref("sale.email_template_edi_sale"),
                email_layout_xmlid="mail.mail_notification_layout_with_responsible_signature",
                subtype_xmlid="mail.mt_comment",
            )
            self.invoice.with_context(email_notification_allow_footer=True).message_post_with_source(
                self.env.ref("account.email_template_edi_invoice"),
                email_layout_xmlid="mail.mail_notification_layout_with_responsible_signature",
                subtype_xmlid="mail.mt_comment",
            )
        self.assertTrue(self._new_mails)
        for subject, body in self._sent_bodies():
            self.assertNoOdoo(body, f"correo «{subject}»")

    def test_reset_password_email(self):
        """Restablecer contraseña: ya solo lo recibe el equipo (el cliente no tiene cuenta)."""
        with self.mock_mail_gateway():
            self.agent.action_reset_password()
        bodies = self._sent_bodies()
        self.assertEqual(len(bodies), 1)
        for subject, body in bodies:
            self.assertNoOdoo(body, f"correo «{subject}»")

    def test_customer_mail_templates(self):
        records = {
            "sale.email_template_edi_sale": self.order,
            "account.email_template_edi_invoice": self.invoice,
            # Cobro con tarjeta (H2): pedido confirmado al pagar y pago recibido.
            "sale.mail_template_sale_confirmation": self.order,
            "sale.mail_template_sale_payment_executed": self.order,
            "pegote_art.mail_template_order_confirmed": self.order,
        }
        for xmlid, record in records.items():
            for lang in ("en_US", "es_ES"):
                template = self.env.ref(xmlid).with_context(lang=lang)
                body = template._render_field("body_html", record.ids)[record.id]
                self.assertNoOdoo(body, f"plantilla {xmlid} [{lang}]")

    # --- Pago --------------------------------------------------------------------------

    def test_order_payment_link_page(self):
        """Enlace de pago del pedido (el que enviará el bot): portal con el formulario de pago."""
        self.order.require_payment = True
        wizard = (
            self.env["payment.link.wizard"]
            .with_context(
                active_model="sale.order",
                active_id=self.order.id,
            )
            .create({})
        )
        url = wizard.link.removeprefix(self.order.get_base_url())
        page = self.get_page(url)
        self.assertIn('id="o_payment_form"', page, "el enlace muestra el formulario de pago")
        self.assertNoOdoo(page, url)

    def test_stripe_payment_page(self):
        """Página de pago del pedido con Stripe (3b · Pago): el enlace que recibe el cliente."""
        stripe = self.env.ref("payment.payment_provider_stripe")
        stripe.write(
            {
                "stripe_secret_key": "sk_test_pegote",
                "stripe_publishable_key": "pk_test_pegote",
                "payment_method_ids": [Command.set(self.env.ref("payment.payment_method_card").ids)],
                "is_published": True,
                "state": "test",
            }
        )
        self.env.ref("payment.payment_method_card").active = True
        week = self.env["pegote.semana"].create({"date_start": "2031-01-06", "capacity": 2})
        self.order.semana_id = week
        self.order.action_pegote_payment_link()
        url = self.order.pegote_payment_url.removeprefix(self.order.get_base_url())
        page = self.get_page(url)
        self.assertIn('id="pegote_payment"', page)
        self.assertIn('data-provider-code="stripe"', page)
        self.assertNoOdoo(page, url)

    def test_order_confirmation_emails(self):
        """Correos al confirmarse el pedido por pago: confirmación del pedido (con su PDF)."""
        with self.mock_mail_gateway():
            self.order.with_context(send_email=True).action_confirm()
        self.assertTrue(self._new_mails)
        for subject, body in self._sent_bodies():
            self.assertNoOdoo(body, f"correo «{subject}»")
            self.assertNoOdoo(subject, f"asunto «{subject}»")

    def test_generic_payment_page(self):
        amount, currency = 230.0, self.env.company.currency_id
        token = payment_utils.generate_access_token(self.customer.id, amount, currency.id, env=self.env)
        url = (
            f"/payment/pay?amount={amount}&currency_id={currency.id}&partner_id={self.customer.id}&access_token={token}"
        )
        page = self.get_page(url)
        self.assertIn('id="o_payment_form"', page, "/payment/pay muestra el formulario de pago")
        self.assertNoOdoo(page, "/payment/pay")

    def test_payment_confirmation_and_status_pages(self):
        for state in ("pending", "done", "cancel", "error"):
            tx = (
                self.env["payment.transaction"]
                .sudo()
                .create(
                    {
                        "provider_id": self.provider.id,
                        "payment_method_id": self.env.ref("payment.payment_method_unknown").id,
                        "reference": f"PEGOTE-TEST-{state}",
                        "amount": 230.0,
                        "currency_id": self.env.company.currency_id.id,
                        "partner_id": self.customer.id,
                        "operation": "online_redirect",
                        "state": state,
                    }
                )
            )
            token = payment_utils.generate_access_token(tx.partner_id.id, tx.amount, tx.currency_id.id, env=self.env)
            url = f"/payment/confirmation?tx_id={tx.id}&access_token={token}"
            self.assertNoOdoo(self.get_page(url), f"confirmación de pago [{state}]")
        self.assertNoOdoo(self.get_page("/payment/status"), "/payment/status")

    # --- PDF ---------------------------------------------------------------------------

    def _assert_report(self, report_xmlid, record):
        report = self.env["ir.actions.report"]
        html, _ = report._render_qweb_html(report_xmlid, record.ids)
        self.assertNoOdoo(html, f"{report_xmlid} (HTML)")
        pdf, _ = report.with_context(force_report_rendering=True)._render_qweb_pdf(report_xmlid, record.ids)
        reader = PdfReader(io.BytesIO(pdf))
        meta = getattr(reader, "metadata", None) or reader.getDocumentInfo() or {}
        visible_meta = {k: v for k, v in meta.items() if v and ODOO_RE.search(str(v))}
        self.assertFalse(visible_meta, f"metadatos del PDF {report_xmlid}: {visible_meta}")

    def test_company_report_layout(self):
        """Presupuesto y factura salen con el layout del sistema Taller (3b · Factura PDF)."""
        company = self.env.ref("base.main_company")
        self.assertEqual(company.external_report_layout_id, self.env.ref("pegote_brand.external_layout_pegote"))
        self.assertEqual(company.email_secondary_color, "#a3161f", "fondo del botón de los correos (Vino)")
        self.assertEqual(company.email_primary_color, "#ffffff", "texto del botón de los correos")
        html, _ = self.env["ir.actions.report"]._render_qweb_html("account.account_invoices", self.invoice.ids)
        html = html.decode() if isinstance(html, bytes) else html
        self.assertIn("o_pegote_layout", html)
        self.assertIn('class="pg-sello"', html)

    def test_quotation_pdf(self):
        self._assert_report("sale.action_report_saleorder", self.order)

    def test_invoice_pdf(self):
        self._assert_report("account.account_invoices", self.invoice)
