import base64

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

PNG = base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


@tagged("post_install", "-at_install", "pegote")
class TestTematica(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_p13", groups="pegote_art.group_pegote_agent")
        cls.admin = new_test_user(cls.env, login="pegote_admin_p13", groups="pegote_art.group_pegote_admin")
        cls.salesman = new_test_user(cls.env, login="vendedor_p13", groups="sales_team.group_sale_salesman_all_leads")
        cls.portal = new_test_user(cls.env, login="portal_p13", groups="base.group_portal")
        cls.general_forbidden = cls.env.ref("pegote_art.elemento_fondo_figurativo")
        cls.general_allowed = cls.env.ref("pegote_art.elemento_colores_fondo")
        cls.tematica = cls.env["pegote.tematica"].create(
            {
                "name": "Hockey P1.3",
                "kind": "sport",
                "description": "Monigotes con stick, fondo a dos colores",
                "image_1920": PNG,
                "element_ids": [
                    Command.create({"name": "Stick", "rule": "allowed"}),
                    Command.create({"name": "Pista con gradas", "rule": "forbidden", "note": "Fondo figurativo"}),
                ],
            }
        )
        cls.other = cls.env["pegote.tematica"].create(
            {"name": "Esquí P1.3", "element_ids": [Command.create({"name": "Esquís", "rule": "allowed"})]}
        )

    # --- Catálogo --------------------------------------------------------------------

    def test_tematica_fields(self):
        self.assertEqual(self.tematica.kind, "sport")
        self.assertEqual(self.other.kind, "sport", "deporte por defecto")
        self.assertTrue(self.tematica.image_128, "la imagen de referencia genera sus miniaturas")
        self.assertEqual(len(self.tematica.element_ids), 2)

    def test_elements_include_general_rules(self):
        stick = self.tematica.element_ids.filtered(lambda e: e.rule == "allowed")
        pista = self.tematica.element_ids.filtered(lambda e: e.rule == "forbidden")
        allowed = self.tematica._get_elements("allowed")
        forbidden = self.tematica._get_elements("forbidden")
        self.assertIn(stick, allowed)
        self.assertIn(self.general_allowed, allowed)
        self.assertNotIn(pista, allowed)
        self.assertIn(pista, forbidden)
        self.assertIn(self.general_forbidden, forbidden)
        self.assertNotIn(self.other.element_ids, self.tematica._get_elements(), "no mezcla otras temáticas")
        self.assertEqual(self.tematica._get_elements(), allowed | forbidden)

    def test_element_display_name(self):
        self.assertEqual(self.general_forbidden.with_context(lang="es_ES").display_name.split(" (")[-1], "Prohibido)")
        stick = self.tematica.element_ids.filtered(lambda e: e.name == "Stick")
        self.assertEqual(stick.with_context(lang="es_ES").display_name, "Stick (Permitido)")

    def test_delete_tematica_deletes_its_elements(self):
        elements = self.tematica.element_ids
        self.tematica.unlink()
        self.assertFalse(elements.exists())
        self.assertTrue(self.general_forbidden.exists(), "las reglas generales no dependen de ninguna temática")

    def test_archived_tematica_keeps_elements(self):
        self.tematica.action_archive()
        self.assertFalse(self.env["pegote.tematica"].search([("name", "=", "Hockey P1.3")]))
        self.assertEqual(len(self.tematica.element_ids), 2)

    # --- Datos iniciales ---------------------------------------------------------------

    def test_initial_data(self):
        tematicas = self.env["pegote.tematica"].search([])
        for xmlid in ("tematica_futbol", "tematica_padel", "tematica_baloncesto"):
            self.assertIn(self.env.ref(f"pegote_art.{xmlid}"), tematicas)
        self.assertFalse(self.general_forbidden.tematica_id)
        self.assertEqual(self.general_forbidden.rule, "forbidden")
        futbol = self.env.ref("pegote_art.tematica_futbol")
        self.assertTrue(futbol.element_ids)
        self.assertIn(self.general_forbidden, futbol._get_elements("forbidden"))

    # --- Permisos --------------------------------------------------------------------

    def test_agent_reads_but_does_not_manage(self):
        tematica = self.tematica.with_user(self.agent)
        self.assertEqual(tematica.name, "Hockey P1.3")
        self.assertTrue(tematica._get_elements("forbidden"))
        self.assertTrue(tematica.image_128)
        with self.assertRaises(AccessError):
            tematica.write({"name": "Hockey hielo"})
        with self.assertRaises(AccessError):
            self.env["pegote.tematica.elemento"].with_user(self.agent).create(
                {"name": "Disco", "tematica_id": self.tematica.id}
            )
        with self.assertRaises(AccessError):
            self.general_forbidden.with_user(self.agent).unlink()

    def test_admin_manages(self):
        Tematica = self.env["pegote.tematica"].with_user(self.admin)
        tematica = Tematica.create(
            {"name": "Vela P1.3", "kind": "design", "element_ids": [Command.create({"name": "Barco"})]}
        )
        tematica.element_ids.write({"rule": "forbidden"})
        general = self.env["pegote.tematica.elemento"].with_user(self.admin).create({"name": "Purpurina"})
        general.unlink()
        tematica.unlink()

    def test_no_pegote_role_has_no_access(self):
        for user in (self.salesman, self.portal):
            with self.subTest(user=user.login):
                with self.assertRaises(AccessError):
                    self.tematica.with_user(user).read(["name"])
                with self.assertRaises(AccessError):
                    self.general_forbidden.with_user(user).read(["name"])
