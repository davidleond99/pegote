"""Herramientas del asistente (P3.3).

Cada una se llama aquí directamente. No hay cliente del modelo de IA ni de Stripe.
"""

import base64
from pathlib import Path

import pytz

from odoo.tests import tagged

from odoo.addons.pegote_art.services import tools

from .common import PegoteCase, table_price


@tagged("post_install", "-at_install", "pegote")
class TestTools(PegoteCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.theme = cls.env["pegote.tematica"].create({"name": "Fútbol P3.3"})
        cls.week = cls._week()
        cls.full_week = cls._week(offset=1, capacity=0)

    def _conversation(self):
        return self.env["pegote.conversacion"].with_user(self.agent).create({"name": "Prueba P3.3"})

    def _call(self, conversation, name, arguments=None):
        return tools.call(conversation.env, name, arguments, conversation)

    def test_tool_definitions_do_not_call_a_model(self):
        source = Path(tools.__file__).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"(?im)^\s*(import|from)\s+(stripe|anthropic)\b")
        self.assertNotRegex(source, r"\b(stripe|anthropic)\.")
        specs = tools.definitions(self.env)
        self.assertEqual([spec["name"] for spec in specs], list(tools.TOOL_NAMES))
        sizes = self.env["sale.order"]._fields["pegote_size"].get_values(self.env)
        precio = next(spec for spec in specs if spec["name"] == "precio")
        self.assertEqual(precio["parameters"]["size"]["enum"], sizes)
        missing = tools.call(self.env, "no_existe", {})
        self.assertFalse(missing["ok"])
        self.assertEqual(missing["error"], "unknown_tool")

    def test_precio_matches_the_table(self):
        quoted = tools.call(self.env, "precio", {"size": "medium", "monigotes": 2, "frame": True})
        self.assertTrue(quoted["ok"])
        self.assertEqual(quoted["total"], table_price("medium", 2, True))
        self.assertEqual(quoted["monigotes"], 2)
        self.assertFalse(quoted["manual"])
        self.assertEqual(self.env["sale.order"].search_count([("partner_id.name", "=", "Prueba P3.3")]), 0)

    def test_precio_custom_has_no_invented_amount_and_unknown_size_fails(self):
        quoted = tools.call(self.env, "precio", {"size": "custom"})
        self.assertTrue(quoted["ok"])
        self.assertTrue(quoted["manual"])
        self.assertIsNone(quoted["total"])
        self.assertIsNone(quoted["lines"][0]["price_unit"])
        refused = tools.call(self.env, "precio", {"size": "huge"})
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"], "invalid")

    def test_disponibilidad_returns_real_weeks(self):
        result = tools.call(self.env, "disponibilidad", {"limit": 2})
        self.assertTrue(result["ok"])
        self.assertEqual(len(result["weeks"]), 2)
        for row in result["weeks"]:
            week = self.env["pegote.semana"].browse(row["id"])
            self.assertTrue(week.exists())
            self.assertFalse(week.blocked)
            self.assertEqual(row["date_start"], week.date_start.isoformat())
            self.assertGreater(row["free"], 0)
            self.assertNotIn("€", str(row))
        # Se propone la primera libre, no la lista entera (Alberto, 2026-12-12).
        self.assertEqual(result["suggested_week_id"], result["weeks"][0]["id"])
        self.assertIn("primera semana", result["note"])

    def test_guardar_pedido_writes_the_order_and_refuses_an_unknown_theme(self):
        conversation = self._conversation()
        saved = self._call(
            conversation,
            "guardar_pedido",
            {"size": "medium", "monigotes": 2, "frame": False, "tematica": self.theme.name, "semana_id": self.week.id},
        )
        order = conversation.order_id
        self.assertTrue(saved["ok"])
        self.assertEqual(order.pegote_size, "medium")
        self.assertEqual(order.pegote_monigote_qty, 2)
        self.assertFalse(order.pegote_frame)
        self.assertEqual(order.tematica_id, self.theme)
        self.assertEqual(order.semana_id, self.week)
        self.assertEqual(order.conversation_phase, "information")
        self.assertEqual(order.pegote_channel, "manual")
        self.assertEqual(saved["total"], table_price("medium", 2, False))
        unknown = self._call(conversation, "guardar_pedido", {"tematica": "Boda en la playa P3.3"})
        self.assertFalse(unknown["ok"])
        self.assertEqual(unknown["error"], "unknown_theme")
        self.assertFalse(self.env["pegote.tematica"].search_count([("name", "=", "Boda en la playa P3.3")]))
        self.assertEqual(order.tematica_id, self.theme)
        again = self._call(conversation, "guardar_pedido", {"frame": True})
        self.assertEqual(again["order_id"], order.id)
        self.assertTrue(order.pegote_frame)
        self.assertEqual(again["total"], table_price("medium", 2, True))

    def test_guardar_pedido_refuses_a_full_week(self):
        conversation = self._conversation()
        refused = self._call(conversation, "guardar_pedido", {"semana_id": self.full_week.id})
        self.assertFalse(refused["ok"])
        self.assertEqual(refused["error"], "no_room")
        self.assertFalse(conversation.order_id.semana_id)

    def test_guardar_monigote_creates_and_updates(self):
        conversation = self._conversation()
        self._call(conversation, "guardar_pedido", {"size": "small", "monigotes": 1})
        created = self._call(conversation, "guardar_monigote", {"name": "Papá", "hair_color": "Castaño"})
        monigote = conversation.order_id.monigote_ids
        self.assertTrue(created["ok"])
        self.assertEqual(monigote.name, "Papá")
        self.assertEqual(monigote.hair_color, "Castaño")
        photo = (
            self.env["ir.attachment"]
            .with_user(self.agent)
            .create(
                {
                    "name": "papa.png",
                    "datas": base64.b64encode(b"png"),
                    "res_model": "pegote.conversacion",
                    "res_id": conversation.id,
                }
            )
        )
        updated = self._call(
            conversation,
            "guardar_monigote",
            {"monigote_id": monigote.id, "clothing": "Camiseta roja", "photo_ids": [photo.id]},
        )
        self.assertEqual(updated["clothing"], "Camiseta roja")
        self.assertEqual(monigote.photo_ids, photo)
        missing = self._call(conversation, "guardar_monigote", {})
        self.assertEqual(missing["error"], "invalid")

    def test_guardar_monigote_refuses_a_photo_from_elsewhere(self):
        """Un número de adjunto que no llegó en esta conversación no vale: podría ser de otro cliente."""
        conversation = self._conversation()
        self._call(conversation, "guardar_pedido", {"size": "small", "monigotes": 1})
        created = self._call(conversation, "guardar_monigote", {"name": "Papá"})
        other = self._conversation()
        for res_model, res_id in ((False, False), ("pegote.conversacion", other.id)):
            foreign = self.env["ir.attachment"].create(
                {"name": "ajena.pdf", "datas": base64.b64encode(b"pdf"), "res_model": res_model, "res_id": res_id}
            )
            refused = self._call(
                conversation, "guardar_monigote", {"monigote_id": created["monigote_id"], "photo_ids": [foreign.id]}
            )
            self.assertFalse(refused["ok"])
            self.assertEqual(refused["error"], "not_found")
            self.assertFalse(conversation.order_id.monigote_ids.photo_ids)

    def test_crear_pago_reserves_the_week_and_returns_the_order_link(self):
        conversation = self._conversation()
        self._call(conversation, "guardar_pedido", {})
        order = conversation.order_id
        early = self._call(conversation, "crear_pago")
        self.assertFalse(early["ok"])
        self.assertEqual(early["error"], "payment_unavailable")
        self.assertFalse(early["ready"])
        self.assertIn("week", early["missing"])
        self.assertIn("price", early["missing"])
        self.assertNotIn("url", early)
        self.assertEqual(order.pegote_stage, "inquiry")
        self._call(
            conversation,
            "guardar_pedido",
            {"size": "medium", "monigotes": 1, "frame": False, "semana_id": self.week.id},
        )
        ready = self._call(conversation, "crear_pago")
        self.assertTrue(ready["ok"])
        self.assertEqual(order.pegote_stage, "pending_payment")
        self.assertTrue(order.pegote_has_reservation)
        self.assertTrue(order._has_to_be_paid())
        self.assertIn(f"/my/orders/{order.id}?access_token={order.access_token}", ready["url"])
        self.assertEqual(ready["amount"], table_price("medium", 1, False))
        self.assertEqual(ready["week"], self.week.name)
        again = self._call(conversation, "crear_pago")
        self.assertEqual(again["url"], ready["url"], "Con la reserva vigente, el mismo enlace.")
        self.assertEqual(again["reserved_until"], ready["reserved_until"])

    def test_crear_pago_says_until_when_in_words_and_local_time(self):
        """«miércoles 16 de diciembre a las 20:43»: ni la fecha en bruto ni la hora UTC."""
        conversation = self._conversation()
        self._call(
            conversation,
            "guardar_pedido",
            {"size": "medium", "monigotes": 1, "frame": False, "semana_id": self.week.id},
        )
        ready = self._call(conversation, "crear_pago")
        until = conversation.order_id.pegote_reserved_until
        local = pytz.utc.localize(until).astimezone(pytz.timezone("Europe/Madrid"))
        self.assertIn(f"{local.day} de ", ready["reserved_until"])
        self.assertTrue(ready["reserved_until"].endswith(f"a las {local:%H:%M}"), ready["reserved_until"])
        self.assertNotRegex(ready["reserved_until"], r"\d{4}-\d{2}-\d{2}")

    def test_guardar_monigote_adds_photos_and_a_group_photo_fits_two_cards(self):
        conversation = self._conversation()
        self._call(conversation, "guardar_pedido", {"size": "small", "monigotes": 2})
        first, second = (
            self.env["ir.attachment"].create(
                {
                    "name": name,
                    "datas": base64.b64encode(b"png"),
                    "res_model": "pegote.conversacion",
                    "res_id": conversation.id,
                }
            )
            for name in ("uno.png", "grupo.png")
        )
        conversation.store_customer_text("", author=False, photos=first)
        conversation.store_customer_text("Salimos los dos", author=False, photos=second)
        self.assertEqual(conversation.message_ids.mapped("body"), ["📷 Foto", "Salimos los dos"])
        self.assertIn(f"n.º {first.id}, {second.id}", tools.order_state(conversation))
        papa = self._call(conversation, "guardar_monigote", {"name": "Papá", "photo_ids": [first.id]})
        self._call(conversation, "guardar_monigote", {"monigote_id": papa["monigote_id"], "photo_ids": [second.id]})
        mama = self._call(conversation, "guardar_monigote", {"name": "Mamá", "photo_ids": [second.id]})
        monigotes = conversation.order_id.monigote_ids
        papa_card, mama_card = monigotes.browse(papa["monigote_id"]), monigotes.browse(mama["monigote_id"])
        self.assertEqual(papa_card.photo_ids, first | second)
        # La foto de grupo es una copia para Mamá: cada ficha nombra y borra la suya.
        self.assertNotEqual(mama_card.photo_ids, second)
        self.assertEqual(mama_card.photo_ids.checksum, second.checksum)
        self.assertIn("Mamá", mama_card.photo_ids.name)
        self.assertNotIn("Mamá", " ".join(papa_card.photo_ids.mapped("name")))
        self.assertNotIn("no están en ninguna ficha", tools.order_state(conversation))
        mama_card.unlink()
        self.assertTrue(second.exists())

    def test_crear_pago_does_not_reserve_a_full_week(self):
        conversation = self._conversation()
        self._call(
            conversation,
            "guardar_pedido",
            {"size": "medium", "monigotes": 1, "frame": False, "semana_id": self.week.id},
        )
        self.week.capacity = 0
        result = self._call(conversation, "crear_pago")
        self.assertFalse(result["ok"])
        self.assertIn("room", result["missing"])
        self.assertEqual(conversation.order_id.pegote_stage, "inquiry")

    def test_escalar_hands_off_once_and_estado_reads_the_order(self):
        conversation = self._conversation()
        handed = self._call(conversation, "escalar", {"reason": "Quiere una medida que no está en la tabla"})
        self.assertTrue(handed["ok"])
        self.assertTrue(conversation.handed_off)
        self.assertFalse(handed["order_id"])
        self._call(conversation, "guardar_pedido", {"size": "custom"})
        order = conversation.order_id
        activity_type = self.env.ref("pegote_art.mail_activity_type_handoff")
        activities = order.activity_ids.filtered(lambda activity: activity.activity_type_id == activity_type)
        self.assertEqual(len(activities), 1)
        self._call(conversation, "escalar", {"reason": "Sigue queriendo esa medida"})
        activities = order.activity_ids.filtered(lambda activity: activity.activity_type_id == activity_type)
        self.assertEqual(len(activities), 1)
        status = self._call(conversation, "estado_pedido")
        self.assertTrue(status["ok"])
        self.assertEqual(status["order"], order.name)
        self.assertEqual(status["stage"], "inquiry")
        self.assertEqual(status["stage_label"], "Consulta")
        self.assertEqual(status["phase"], "information")
        self.assertTrue(status["manual"])
        self.assertIsNone(status["total"])
        self.assertNotIn("Odoo", str(status))
        order.pegote_stage = "quote"
        self.assertEqual(self._call(conversation, "estado_pedido")["stage_label"], "Presupuesto")

    def test_order_state_tells_the_assistant_what_is_saved(self):
        conversation = self._conversation()
        self.assertIn("no hay pedido", tools.order_state(conversation))
        self._call(
            conversation,
            "guardar_pedido",
            {"size": "small", "monigotes": 2, "frame": True, "tematica": self.theme.name, "semana_id": self.week.id},
        )
        state = tools.order_state(conversation)
        self.assertIn("Tamaño: Pequeño", state)
        self.assertIn("Monigotes: 2", state)
        self.assertIn("Marco: sí", state)
        self.assertIn(f"Temática: {self.theme.name}", state)
        self.assertIn(f"Semana: semana {self.week.date_start.isocalendar()[1]}", state)
        self.assertIn("Fichas de los monigotes: a medias", state)
        self.assertIn("Datos del cliente que faltan: nombre", state)
        # Sin importes ni fechas: esos solo los da la herramienta en el turno.
        self.assertNotIn("€", state)
        self.assertNotRegex(state, r"\d{2}/\d{2}|dic|ene")
