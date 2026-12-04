"""Prompt y conocimiento del asistente (P3.4).

El texto publicado dice qué es un Pegote, responde lo habitual, lista los
tamaños sin precios y deja claro que no hay fondos figurativos. Se edita y
se publica en versiones. No nombra el software. ``reply()`` sigue sin llamar
al modelo.
"""

from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.pegote_art.services import engine
from odoo.addons.pegote_art.services.prompt import DEFAULT_SIGNATURE, system_prompt

from .common import PegoteCase

PRICES = ("190", "230", "290", "380", "€")
SIZES = (
    "Pequeño (27×19 cm)",
    "Mediano (33×24 cm)",
    "Grande (41×33 cm)",
    "Grande Plus (38×55 cm)",
    "Personalizado",
)
TOOLS = (
    "precio",
    "disponibilidad",
    "guardar_pedido",
    "tematica",
    "guardar_monigote",
    "monigotes",
    "datos_cliente",
    "crear_pago",
    "escalar",
    "estado_pedido",
)


@tagged("post_install", "-at_install", "pegote")
class TestPrompt(PegoteCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.prompt = cls.env.ref("pegote_art.prompt_pegote")
        cls.article = cls.env.ref("pegote_art.conocimiento_que_es")

    def _arch(self, user):
        return self.env["pegote.conversacion"].with_user(user).get_views([(False, "form")])["views"]["form"]["arch"]

    def test_seed_is_what_the_step_asks(self):
        articles = self.prompt.knowledge_ids
        self.assertEqual(set(articles.mapped("kind")), {"what", "faq", "sizes", "style"})
        self.assertGreaterEqual(len(articles.filtered(lambda article: article.kind == "faq")), 1)
        text = "\n".join(articles.mapped("name") + articles.mapped("body"))
        self.assertIn("monigote", text.lower())
        self.assertIn("figurativ", text)
        self.assertNotIn("Odoo", text)
        for price in PRICES:
            self.assertNotIn(price, text)

    def test_published_prompt_uses_tools_and_forbids_the_software(self):
        body = system_prompt(self.env)
        self.assertEqual(body, self.prompt.published_version_id.body)
        self.assertEqual(self.prompt.version_label, "Versión 1")
        self.assertIn("pintado a mano", body)
        self.assertIn("Cómo se encarga", body)
        self.assertIn("figurativ", body)
        self.assertIn("Nunca menciones el programa", body)
        self.assertIn(DEFAULT_SIGNATURE, body)
        self.assertIn("cercanas", body)
        for label in SIZES:
            self.assertIn(label, body)
        for name in TOOLS:
            self.assertIn(name, body)
        self.assertNotIn("Odoo", body)
        for price in PRICES:
            self.assertNotIn(price, body)
        conversation = self.env["pegote.conversacion"].create({})
        self.assertEqual(engine.reply(conversation), engine.PENDING_REPLY)
        self.assertNotIn(engine.PENDING_REPLY, body)

    def test_draft_is_not_what_the_assistant_uses_until_publish(self):
        first = self.prompt.published_version_id
        original = first.body
        conversation = self.env["pegote.conversacion"].with_user(self.admin).create({})
        conversation.prompt_signature = "Hasta pronto"
        self.assertEqual(self.prompt.signature, "Hasta pronto")
        self.assertEqual(first.body, original)
        self.assertNotIn("Hasta pronto", system_prompt(self.env))
        self.assertIn("sin publicar", self.prompt.version_label)
        self.prompt.with_user(self.admin).action_publish()
        self.assertEqual(first.body, original)
        self.assertNotEqual(self.prompt.published_version_id, first)
        self.assertIn("Hasta pronto", system_prompt(self.env))
        self.assertNotIn("sin publicar", self.prompt.version_label)
        self.assertEqual(self.prompt.published_version_id.user_id, self.admin)

    def test_tone_is_published_with_the_version(self):
        self.prompt.with_user(self.admin).set_tone("neutral")
        self.assertNotIn("sobrio", system_prompt(self.env))
        self.prompt.with_user(self.admin).action_publish()
        self.assertIn("sobrio", system_prompt(self.env))
        with self.assertRaises(UserError):
            self.prompt.set_tone("gracioso")

    def test_restore_puts_the_draft_back_and_keeps_the_published_one(self):
        first = self.prompt.published_version_id
        self.article.with_user(self.admin).body = "Texto editado para la versión dos."
        self.prompt.with_user(self.admin).action_publish()
        published = system_prompt(self.env)
        self.assertIn("versión dos", published)
        first.with_user(self.admin).action_restore()
        self.assertIn("pintado a mano", self.article.body)
        self.assertEqual(system_prompt(self.env), published)
        self.prompt.with_user(self.admin).action_publish()
        self.assertIn("pintado a mano", system_prompt(self.env))
        self.assertNotIn("versión dos", system_prompt(self.env))

    def test_missing_style_limit_cannot_be_published(self):
        self.env.ref("pegote_art.conocimiento_estilo").with_user(self.admin).active = False
        with self.assertRaises(UserError):
            self.prompt.with_user(self.admin).action_publish()

    def test_software_and_prices_cannot_be_saved(self):
        with self.assertRaises(ValidationError):
            self.article.with_user(self.admin).write({"body": "Está hecho con Odoo."})
        with self.assertRaises(ValidationError):
            self.article.with_user(self.admin).write({"name": "Cuesta 10 €"})
        with self.assertRaises(ValidationError):
            self.prompt.with_user(self.admin).signature = "   "
        self.env["pegote.tematica.elemento"].with_user(self.admin).create(
            {"name": "Un importe en la regla", "rule": "forbidden", "note": "Sale por 10 €"}
        )
        with self.assertRaises(ValidationError):
            self.prompt.with_user(self.admin).action_publish()

    def test_versions_are_not_edited_or_deleted(self):
        version = self.prompt.published_version_id
        with self.assertRaises(AccessError):
            version.with_user(self.admin).write({"signature": "Otra"})
        with self.assertRaises(AccessError):
            version.with_user(self.admin).unlink()
        with self.assertRaises(UserError):
            version.unlink()

    def test_agent_reads_the_prompt_and_cannot_change_it(self):
        style = self.env.ref("pegote_art.conocimiento_estilo")
        self.assertIn("figurativ", style.with_user(self.agent).body)
        with self.assertRaises(AccessError):
            self.prompt.with_user(self.agent).write({"signature": "No"})
        with self.assertRaises(UserError):
            self.prompt.with_user(self.agent).action_publish()
        conversation = self.env["pegote.conversacion"].with_user(self.agent).create({})
        with self.assertRaises(AccessError):
            conversation.prompt_signature = "No"
        arch = self._arch(self.agent)
        self.assertNotIn("Publicar versión", arch)
        self.assertIn("Escribe como si fueras un cliente", arch)

    def test_admin_screen_shows_tone_signature_and_knowledge(self):
        arch = self._arch(self.admin)
        for snippet in (
            "Respuestas automáticas en Instagram",
            "Cercano",
            "Neutro",
            "Firma",
            "Conocimiento",
            "Publicar versión",
        ):
            self.assertIn(snippet, arch)
        self.assertNotIn("Odoo", arch)
        prompt_arch = self.prompt.with_user(self.admin).get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn("Cómo se presenta", prompt_arch)
        self.assertIn("Versiones", prompt_arch)
        self.assertNotIn("Odoo", prompt_arch)
