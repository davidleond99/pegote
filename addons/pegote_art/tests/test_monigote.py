import base64

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

PNG = base64.b64encode(
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xf8\x0f\x00\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


@tagged("post_install", "-at_install", "pegote")
class TestMonigote(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_p12", groups="pegote_art.group_pegote_agent")
        cls.admin = new_test_user(cls.env, login="pegote_admin_p12", groups="pegote_art.group_pegote_admin")
        cls.salesman = new_test_user(cls.env, login="vendedor_p12", groups="sales_team.group_sale_salesman_all_leads")
        cls.portal = new_test_user(cls.env, login="portal_p12", groups="base.group_portal")
        cls.customer = cls.env["res.partner"].create({"name": "Cliente P1.2"})
        cls.product = cls.env["product.product"].create({"name": "Pegote Mediano", "list_price": 230.0})

    def _order(self, user=None, **values):
        model = self.env["sale.order"].with_user(user) if user else self.env["sale.order"]
        return model.create({"partner_id": self.customer.id, **values})

    def _photo(self, user=None, name="foto.png"):
        model = self.env["ir.attachment"].with_user(user) if user else self.env["ir.attachment"]
        return model.create({"name": name, "datas": PNG, "mimetype": "image/png"})

    def _attachments_of(self, monigotes):
        return (
            self.env["ir.attachment"]
            .sudo()
            .search([("res_model", "=", "pegote.monigote"), ("res_id", "in", monigotes.ids)])
        )

    # --- Creación --------------------------------------------------------------------

    def test_several_monigotes_per_order(self):
        order = self._order(
            user=self.agent,
            monigote_ids=[
                Command.create(
                    {
                        "name": "Papá",
                        "hair_color": "Castaño",
                        "hair_type": "Corto",
                        "clothing": "Camiseta del Betis",
                        "accessories": "Gafas",
                        "notes": "Barba de tres días",
                    }
                ),
                Command.create({"name": "Lucía", "hair_color": "Rubio", "hair_type": "Coleta"}),
                Command.create({}),
            ],
        )
        self.assertEqual(order.monigote_count, 3)
        papa, lucia, sin_nombre = order.monigote_ids
        self.assertRecordValues(
            papa,
            [
                {
                    "hair_color": "Castaño",
                    "hair_type": "Corto",
                    "clothing": "Camiseta del Betis",
                    "accessories": "Gafas",
                    "notes": "Barba de tres días",
                }
            ],
        )
        self.assertEqual(papa.display_name, "Monigote 1 · Papá")
        self.assertEqual(lucia.display_name, "Monigote 2 · Lucía")
        self.assertEqual(sin_nombre.display_name, "Monigote 3")

    def test_order_without_monigotes(self):
        order = self._order()
        self.assertEqual(order.monigote_count, 0)

    def test_monigote_requires_order(self):
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.env["pegote.monigote"].create({"name": "Huérfano"})
            self.env.flush_all()

    def test_photos_are_linked_to_monigote(self):
        photos = self._photo(self.agent, "pelo.png") | self._photo(self.agent, "ropa.png")
        order = self._order(user=self.agent, monigote_ids=[Command.create({"name": "Papá"})])
        monigote = order.monigote_ids
        monigote.write({"photo_ids": [Command.set(photos.ids)]})
        self.assertEqual(monigote.photo_count, 2)
        self.assertEqual(set(photos.mapped("res_model")), {"pegote.monigote"})
        self.assertEqual(set(photos.mapped("res_id")), {monigote.id})

    def test_photos_on_create(self):
        photo = self._photo()
        order = self._order(monigote_ids=[Command.create({"photo_ids": [Command.link(photo.id)]})])
        self.assertEqual(photo.res_id, order.monigote_ids.id)

    def test_copy_order_copies_monigotes_without_photos(self):
        order = self._order(
            monigote_ids=[
                Command.create({"name": "Papá", "hair_color": "Castaño", "photo_ids": [Command.link(self._photo().id)]})
            ]
        )
        copy = order.copy()
        self.assertEqual(copy.monigote_ids.mapped("name"), ["Papá"])
        self.assertEqual(copy.monigote_ids.hair_color, "Castaño")
        self.assertFalse(copy.monigote_ids.photo_ids)
        self.assertEqual(order.monigote_ids.photo_count, 1, "el original conserva su foto")

    # --- Borrado ---------------------------------------------------------------------

    def test_delete_monigote_deletes_its_photos(self):
        order = self._order(
            monigote_ids=[
                Command.create({"name": "Papá", "photo_ids": [Command.link(self._photo().id)]}),
                Command.create({"name": "Lucía", "photo_ids": [Command.link(self._photo().id)]}),
            ]
        )
        papa, lucia = order.monigote_ids
        papa_photo = papa.photo_ids
        papa.unlink()
        self.assertFalse(papa_photo.exists())
        self.assertEqual(order.monigote_ids, lucia)
        self.assertTrue(lucia.photo_ids.exists())

    def test_delete_order_cascades_to_monigotes_and_photos(self):
        order = self._order(
            user=self.agent,
            monigote_ids=[
                Command.create({"name": "Papá", "photo_ids": [Command.link(self._photo(self.agent).id)]}),
                Command.create({"name": "Lucía", "photo_ids": [Command.link(self._photo(self.agent).id)]}),
            ],
        )
        monigotes = order.monigote_ids
        photos = monigotes.photo_ids
        self.assertEqual(len(self._attachments_of(monigotes)), 2)
        order.with_user(self.admin).unlink()  # borrar pedidos es del administrador
        self.assertFalse(monigotes.exists())
        self.assertFalse(photos.exists())
        self.assertFalse(self._attachments_of(monigotes))

    def test_confirmed_order_keeps_monigotes(self):
        order = self._order(
            order_line=[Command.create({"product_id": self.product.id})],
            monigote_ids=[Command.create({"name": "Papá", "photo_ids": [Command.link(self._photo().id)]})],
        )
        order.action_confirm()
        with self.assertRaises(UserError):
            order.unlink()
        self.assertTrue(order.monigote_ids.exists())
        self.assertTrue(order.monigote_ids.photo_ids.exists())

    # --- Permisos --------------------------------------------------------------------

    def test_agent_manages_monigotes(self):
        order = self._order(user=self.agent)
        Monigote = self.env["pegote.monigote"].with_user(self.agent)
        monigote = Monigote.create({"order_id": order.id, "name": "Papá"})
        monigote.write({"hair_color": "Moreno", "photo_ids": [Command.link(self._photo(self.agent).id)]})
        self.assertEqual(monigote.photo_ids.with_user(self.agent).name, "foto.png")
        monigote.unlink()

    def test_salesman_without_pegote_role_has_no_access(self):
        order = self._order(monigote_ids=[Command.create({"name": "Papá"})])
        with self.assertRaises(AccessError):
            order.monigote_ids.with_user(self.salesman).read(["name"])
        with self.assertRaises(AccessError):
            self.env["pegote.monigote"].with_user(self.salesman).create({"order_id": order.id})

    def test_portal_has_no_access(self):
        order = self._order(
            monigote_ids=[Command.create({"name": "Papá", "photo_ids": [Command.link(self._photo().id)]})]
        )
        with self.assertRaises(AccessError):
            order.monigote_ids.with_user(self.portal).read(["name"])
        with self.assertRaises(AccessError):
            order.monigote_ids.photo_ids.with_user(self.portal).read(["datas"])
