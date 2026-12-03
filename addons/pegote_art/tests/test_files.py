"""Contrato de los archivos de un monigote (P2.9).

Formatos: el expediente conserva la extensión del nombre (en minúsculas) y, si no hay,
la deduce del tipo. La ficha de producción solo incrusta png, jpg y gif, y lo decide
por el contenido, no por el nombre.

Tamaños: ``file_size`` es el tamaño en bytes del archivo. Pegote no rechaza por tamaño.

Permisos: la foto, una vez ligada al monigote, se lee y se borra con los mismos
permisos que el monigote. El cliente y quien no es del taller no llegan al contenido.
"""

import base64

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged

# nombre original, tipo, contenido, sufijo del expediente, ¿entra en el PDF?
FORMATS = (
    ("pelo.png", "image/png", b"\x89PNG\r\n", ".png", True),
    ("pelo.jpg", "image/jpeg", b"\xff\xd8\xff", ".jpg", True),
    ("pelo.JPG", "image/jpeg", b"\xff\xd8\xff", ".jpg", True),
    ("pelo.jpeg", "image/jpeg", b"\xff\xd8\xff", ".jpeg", True),
    ("pelo.gif", "image/gif", b"GIF89a", ".gif", True),
    ("pelo.webp", "image/webp", b"RIFF", ".webp", False),
    ("nota.pdf", "application/pdf", b"%PDF-1.4", ".pdf", False),
    ("nota.heic", "image/heic", b"\x00\x00\x00\x18ftypheic", ".heic", False),
    ("falso.png", "image/png", b"not-a-png", ".png", False),
    ("referencia", "image/gif", b"GIF89a", ".gif", True),
    # Sin extensión y tipo genérico: Odoo olfatea el contenido (texto plano → .txt).
    ("boceto", "application/octet-stream", b"abc", ".txt", False),
)

# Pegote no pone tope: se guarda el archivo entero y file_size cuenta los bytes, no el base64.
SIZES = (1, 1024, 64 * 1024)

# leer el contenido, añadir una foto, borrar el archivo
PHOTO_RIGHTS = {
    "agent": "rau",
    "admin": "rau",
    "salesman": "",
    "internal": "",
    "portal": "",
    "portal_other": "",
}


@tagged("post_install", "-at_install", "pegote")
class TestFiles(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.users = {
            "agent": new_test_user(cls.env, login="pegote_agente_p29", groups="pegote_art.group_pegote_agent"),
            "admin": new_test_user(cls.env, login="pegote_admin_p29", groups="pegote_art.group_pegote_admin"),
            "salesman": new_test_user(cls.env, login="vendedor_p29", groups="sales_team.group_sale_salesman"),
            "internal": new_test_user(cls.env, login="interno_p29", groups="base.group_user"),
            "portal": new_test_user(cls.env, login="portal_p29", groups="base.group_portal"),
            "portal_other": new_test_user(cls.env, login="portal_otro_p29", groups="base.group_portal"),
        }

    def _monigote(self, raw=b"\x89PNG\r\n", name="pelo.png", mimetype="image/png", **order_values):
        order = self.env["sale.order"].create({"partner_id": self.users["portal"].partner_id.id, **order_values})
        photo = self.env["ir.attachment"].create(
            {
                "name": name,
                "mimetype": mimetype,
                "datas": base64.b64encode(raw) if raw is not None else False,
            }
        )
        return self.env["pegote.monigote"].create(
            {"order_id": order.id, "name": "Papá", "photo_ids": [Command.link(photo.id)]}
        )

    def _succeeds(self, operation):
        try:
            with self.env.cr.savepoint():
                operation()
            return True
        except AccessError:
            return False

    def test_format_keeps_the_extension_and_printing_follows_the_content(self):
        for name, mimetype, raw, suffix, printable in FORMATS:
            with self.subTest(name=name):
                monigote = self._monigote(raw=raw, name=name, mimetype=mimetype)
                photo = monigote.photo_ids
                self.assertTrue(photo.name.endswith(f" · 1{suffix}"), photo.name)
                self.assertIn("Monigote 1 · Papá", photo.name)
                self.assertEqual(photo.file_size, len(raw))
                sheet = monigote._production_sheet_photos()
                self.assertEqual(photo in sheet["printable"], printable)
                self.assertEqual(photo in sheet["other"], not printable)

    def test_file_size_is_the_raw_length(self):
        prefix = b"\xff\xd8\xff"
        for size in SIZES:
            raw = prefix[:size] if size <= len(prefix) else prefix + b"\x00" * (size - len(prefix))
            with self.subTest(size=size):
                photo = self._monigote(raw=raw, name="grande.jpg", mimetype="image/jpeg").photo_ids
                self.assertEqual(photo.file_size, size)
                self.assertEqual(base64.b64decode(photo.datas), raw)

    def test_empty_file_is_kept_and_not_printed(self):
        monigote = self._monigote(raw=None, name="vacio.png", mimetype="image/png")
        photo = monigote.photo_ids
        self.assertEqual(photo.file_size, 0)
        self.assertFalse(photo.datas)
        self.assertTrue(photo.name.endswith(" · 1.png"))
        self.assertEqual(monigote._production_sheet_photos()["other"], photo)

    def test_who_can_read_add_and_delete_a_photo(self):
        self.assertEqual(set(PHOTO_RIGHTS), set(self.users))
        for role, rights in PHOTO_RIGHTS.items():
            user = self.users[role]
            with self.subTest(role=role, operation="read"):
                photo = self._monigote().photo_ids
                allowed = self._succeeds(lambda photo=photo, user=user: photo.with_user(user).read(["datas"]))
                self.assertEqual(allowed, "r" in rights)
            with self.subTest(role=role, operation="add"):
                monigote = self._monigote()

                def add(monigote=monigote, user=user):
                    extra = (
                        self.env["ir.attachment"]
                        .with_user(user)
                        .create(
                            {"name": "nueva.png", "mimetype": "image/png", "datas": base64.b64encode(b"\x89PNG\r\n")}
                        )
                    )
                    monigote.with_user(user).write({"photo_ids": [Command.link(extra.id)]})

                self.assertEqual(self._succeeds(add), "a" in rights)
            with self.subTest(role=role, operation="delete"):
                photo = self._monigote().photo_ids
                allowed = self._succeeds(lambda photo=photo, user=user: photo.with_user(user).unlink())
                self.assertEqual(allowed, "u" in rights)

    def test_the_salesperson_reads_the_order_not_the_photos(self):
        salesman = self.users["salesman"]
        monigote = self._monigote(user_id=salesman.id)
        monigote.order_id.with_user(salesman).read(["name"])
        with self.assertRaises(AccessError):
            monigote.photo_ids.with_user(salesman).read(["datas"])

    def test_the_customer_reads_the_order_not_the_photos(self):
        portal = self.users["portal"]
        monigote = self._monigote()
        monigote.order_id.with_user(portal).read(["name"])
        with self.assertRaises(AccessError):
            monigote.photo_ids.with_user(portal).read(["datas"])
        with self.assertRaises(AccessError):
            monigote.with_user(portal).read(["name"])
