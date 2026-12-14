"""Webhook de Instagram (P4.2 y P4.3): firma, sin duplicados, foto descargada al momento.

El asistente no corre en la petición. La descarga se simula: ningún test llama a Meta.
"""

import base64
import hashlib
import hmac
import json
import os
import urllib.error
from unittest.mock import Mock, patch

from psycopg2 import IntegrityError

from odoo import SUPERUSER_ID, api
from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.pegote_art.services import engine, instagram, llm, tools

from .common import PegoteCase

SECRET = "secreto-prueba"
TOKEN = "token-prueba"
PHOTO = b"\x89PNG\r\n"


def _raw(payload):
    return json.dumps(payload).encode()


def _sign(raw, secret=SECRET):
    digest = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _notice(mid="m-1", sender="1789", text="Hola", echo=False, attachments=None, kind="instagram"):
    message = {"mid": mid, "text": text}
    if echo:
        message["is_echo"] = True
    if attachments:
        message["attachments"] = attachments
    return {
        "object": kind,
        "entry": [
            {
                "id": "ig-page",
                "messaging": [
                    {"sender": {"id": sender}, "recipient": {"id": "ig-page"}, "timestamp": 1, "message": message}
                ],
            }
        ],
    }


@tagged("post_install", "-at_install", "pegote")
class TestInstagramWebhook(PegoteCase):
    def setUp(self):
        super().setUp()
        # Aunque el entorno tenga token de página, estos tests no escriben en Instagram.
        patcher = patch.dict(os.environ, {instagram.ACCESS_TOKEN_ENV: ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _accept(self, payload, secret=SECRET):
        raw = _raw(payload)
        with patch.dict(os.environ, {instagram.APP_SECRET_ENV: secret, instagram.VERIFY_TOKEN_ENV: TOKEN}):
            self.assertTrue(instagram.signature_ok(raw, _sign(raw, secret)))
            with patch("odoo.addons.pegote_art.models.pegote_conversacion.reply") as reply:
                instagram.accept(self.env, raw)
                reply.assert_not_called()
        return raw

    def _downloaded(self):
        return patch(
            "odoo.addons.pegote_art.services.instagram.fetch_image",
            return_value=(PHOTO, "image/png"),
        )

    def _photos(self, event):
        return self.env["ir.attachment"].search(
            [("res_model", "=", "pegote.instagram.evento"), ("res_id", "=", event.id)]
        )

    def test_rejects_a_bad_signature_and_keeps_nothing(self):
        raw = _raw(_notice())
        with patch.dict(os.environ, {instagram.APP_SECRET_ENV: SECRET}):
            self.assertFalse(instagram.signature_ok(raw, _sign(raw, "otro")))
            self.assertFalse(instagram.signature_ok(raw, ""))
        with patch.dict(os.environ, {instagram.APP_SECRET_ENV: ""}):
            self.assertFalse(instagram.signature_ok(raw, _sign(raw)))
        self.assertFalse(self.env["pegote.instagram.evento"].search([]))
        self.assertFalse(self.env["res.partner"].search([("pegote_instagram_user_id", "!=", False)]))

    def test_saves_text_without_answering_and_ignores_the_replay(self):
        self._accept(_notice())
        event = self.env["pegote.instagram.evento"].search([])
        self.assertEqual(event.state, "pending")
        self.assertEqual(event.conversation_id.channel, "instagram")
        self.assertEqual(event.conversation_id.instagram_user_id, "1789")
        self.assertEqual(event.conversation_id.partner_id.pegote_instagram_user_id, "1789")
        self.assertEqual(event.conversation_id.partner_id.name, "Cliente")
        self.assertEqual(event.conversation_id.message_ids.mapped("role"), ["customer"])
        self.assertFalse(event.conversation_id.message_ids.user_id)

        self._accept(_notice())
        self.assertEqual(len(event.conversation_id.message_ids), 1)
        self.assertEqual(self.env["pegote.instagram.evento"].search_count([]), 1)

        event._cron_pegote_instagram_reply()
        self.assertEqual(event.state, "done")
        self.assertEqual(event.conversation_id.message_ids.mapped("role"), ["customer", "assistant"])
        self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)

    def test_same_person_stays_in_one_conversation(self):
        self._accept(_notice(mid="m-a", text="Primero"))
        self._accept(_notice(mid="m-b", sender="1789", text="Segundo"))
        self._accept(_notice(mid="m-c", sender="2000", text="Otra persona"))
        conversations = self.env["pegote.conversacion"].search([("channel", "=", "instagram")])
        self.assertEqual(len(conversations), 2)
        same = conversations.filtered(lambda conversation: conversation.instagram_user_id == "1789")
        self.assertEqual(same.message_ids.mapped("body"), ["Primero", "Segundo"])
        self.assertEqual(len(same.partner_id), 1)
        people = self.env["res.partner"].search([("pegote_instagram_user_id", "in", ("1789", "2000"))])
        self.assertEqual(set(people.mapped("pegote_instagram_user_id")), {"1789", "2000"})

    def test_echo_and_other_object_are_not_saved(self):
        self._accept(_notice(mid="eco", echo=True, text="Lo enviamos nosotros"))
        self._accept(_notice(mid="pagina", kind="page", text="No es Instagram"))
        self.assertFalse(self.env["pegote.instagram.evento"].search([]))

    def test_a_photo_alone_enters_the_conversation_and_wakes_the_assistant(self):
        """Antes una foto sola no despertaba al asistente: pedía la foto y, al llegar, callaba."""
        photo = _notice(
            mid="foto",
            text="",
            attachments=[{"type": "image", "payload": {"url": "https://cdn.example/foto.jpg"}}],
        )
        with self._downloaded():
            self._accept(photo)
        event = self.env["pegote.instagram.evento"].search([])
        self.assertEqual(event.mid, "foto")
        self.assertEqual(event.state, "pending")
        self.assertTrue(event.has_media)
        self.assertNotIn("cdn.example", event.media or "")
        saved = self._photos(event)
        self.assertEqual(base64.b64decode(saved.datas), PHOTO)
        message = event.conversation_id.message_ids
        self.assertEqual(message.role, "customer")
        self.assertEqual(message.body, "📷 Foto")
        self.assertEqual(message.photo_ids, saved)
        self.assertIn(f"[foto n.º {saved.id}]", llm.history(event.conversation_id)[-1]["content"])
        event._cron_pegote_instagram_reply()
        self.assertEqual(event.state, "done")
        self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)

    def test_photo_then_text_get_a_single_answer(self):
        """Instagram manda la foto y el texto como dos avisos: el asistente contesta una vez."""
        with self._downloaded():
            self._accept(
                _notice(
                    mid="f-1",
                    text="",
                    attachments=[{"type": "image", "payload": {"url": "https://cdn.example/f.jpg"}}],
                )
            )
        self._accept(_notice(mid="f-2", text="Esta es mi familia"))
        events = self.env["pegote.instagram.evento"].search([])
        self.assertEqual(events.mapped("state"), ["pending", "pending"])
        events._cron_pegote_instagram_reply()
        self.assertEqual(events.mapped("state"), ["done", "done"])
        chat = events.conversation_id
        self.assertEqual(chat.message_ids.mapped("role"), ["customer", "customer", "assistant"])

    def test_text_with_a_photo_is_answered_and_the_file_is_already_saved(self):
        with self._downloaded():
            self._accept(
                _notice(
                    mid="mixto",
                    text="Mira",
                    attachments=[{"type": "image", "payload": {"url": "https://cdn.example/mira.jpg"}}],
                )
            )
        event = self.env["pegote.instagram.evento"].search([("mid", "=", "mixto")])
        self.assertEqual(event.state, "pending")
        self.assertTrue(event.has_media)
        self.assertNotIn("cdn.example", event.media or "")
        self.assertEqual(self._photos(event).name, "Instagram · 1.png")
        self.assertEqual(event.conversation_id.message_ids.body, "Mira")
        self.assertEqual(event.conversation_id.message_ids.photo_ids, self._photos(event))
        event._cron_pegote_instagram_reply()
        self.assertEqual(event.state, "done")
        self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)

    def test_photo_is_downloaded_once_and_a_replay_does_not_fetch_it_again(self):
        photo = _notice(
            mid="foto",
            text="",
            attachments=[
                {"type": "image", "payload": {"url": "https://cdn.example/uno.jpg"}},
                {"type": "image", "payload": {"url": "https://cdn.example/dos.jpg"}},
            ],
        )
        with self._downloaded() as fetch:
            self._accept(photo)
            self._accept(photo)
        event = self.env["pegote.instagram.evento"].search([])
        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(self._photos(event).sorted("id").mapped("name"), ["Instagram · 1.png", "Instagram · 2.png"])
        self.assertNotIn("cdn.example", event.media or "")

    def test_a_failed_download_keeps_the_message_and_drops_the_link(self):
        photo = _notice(
            mid="rota",
            text="Te mando la foto",
            attachments=[{"type": "image", "payload": {"url": "https://cdn.example/caducada.jpg"}}],
        )
        with patch("odoo.addons.pegote_art.services.instagram.fetch_image", return_value=None):
            self._accept(photo)
        event = self.env["pegote.instagram.evento"].search([("mid", "=", "rota")])
        self.assertEqual(event.state, "pending")
        self.assertEqual(event.conversation_id.message_ids.body, "Te mando la foto")
        self.assertFalse(self._photos(event))
        self.assertIn('"saved": false', event.media)
        self.assertNotIn("cdn.example", event.media)

    def test_a_video_is_noted_and_not_downloaded(self):
        with self._downloaded() as fetch:
            self._accept(
                _notice(
                    mid="video",
                    text="",
                    attachments=[{"type": "video", "payload": {"url": "https://cdn.example/clip.mp4"}}],
                )
            )
        event = self.env["pegote.instagram.evento"].search([("mid", "=", "video")])
        fetch.assert_not_called()
        self.assertFalse(self._photos(event))
        self.assertIn("video", event.media)
        self.assertNotIn("cdn.example", event.media)
        self.assertEqual(event.state, "waiting_media")

    def test_the_team_reads_the_photo_and_the_customer_does_not(self):
        with self._downloaded():
            self._accept(
                _notice(
                    mid="privada",
                    text="",
                    attachments=[{"type": "image", "payload": {"url": "https://cdn.example/privada.jpg"}}],
                )
            )
        event = self.env["pegote.instagram.evento"].search([("mid", "=", "privada")])
        photo = self._photos(event)
        self.assertEqual(base64.b64decode(photo.with_user(self.agent).datas), PHOTO)
        portal = new_test_user(self.env, login="portal_p43", groups="base.group_portal")
        with self.assertRaises(AccessError):
            photo.with_user(portal).read(["datas"])

    def test_fetch_image_reads_http_and_rejects_the_rest(self):
        self.assertIsNone(instagram.fetch_image("file:///etc/passwd"))
        self.assertIsNone(instagram.fetch_image("nota"))
        response = Mock()
        response.read.return_value = b"\xff\xd8\xff"
        response.headers = {"Content-Type": "image/jpeg"}
        response.__enter__ = lambda *args: response
        response.__exit__ = lambda *args: False
        with patch("urllib.request.urlopen", return_value=response) as opened:
            self.assertEqual(instagram.fetch_image("https://cdn.example/a.jpg"), (b"\xff\xd8\xff", "image/jpeg"))
            self.assertEqual(opened.call_args.kwargs["timeout"], instagram._FETCH_TIMEOUT)
        response.headers = {"Content-Type": "application/octet-stream"}
        response.read.return_value = PHOTO
        with patch("urllib.request.urlopen", return_value=response):
            self.assertEqual(instagram.fetch_image("https://cdn.example/a.jpg"), (PHOTO, "image/png"))
        response.headers = {"Content-Type": "text/html"}
        response.read.return_value = b"<html>"
        with patch("urllib.request.urlopen", return_value=response):
            self.assertIsNone(instagram.fetch_image("https://cdn.example/a.jpg"))
        with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("caido")):
            self.assertIsNone(instagram.fetch_image("https://cdn.example/a.jpg"))

    def test_subscription_challenge(self):
        with patch.dict(os.environ, {instagram.VERIFY_TOKEN_ENV: TOKEN}):
            self.assertEqual(instagram.subscription_challenge("subscribe", TOKEN, "1158201444"), "1158201444")
            self.assertIsNone(instagram.subscription_challenge("subscribe", "otro", "1158201444"))
            self.assertIsNone(instagram.subscription_challenge("unsubscribe", TOKEN, "1158201444"))
        with patch.dict(os.environ, {instagram.VERIFY_TOKEN_ENV: ""}):
            self.assertIsNone(instagram.subscription_challenge("subscribe", TOKEN, "1158201444"))

    def test_simulator_does_not_open_an_instagram_conversation(self):
        self._accept(_notice())
        opened = self.env["pegote.conversacion"].with_user(self.agent).action_open_simulator()
        conversation = self.env["pegote.conversacion"].browse(opened["res_id"])
        self.assertEqual(conversation.channel, "simulator")
        self.assertFalse(conversation.partner_id.pegote_instagram_user_id)


@tagged("post_install", "-at_install", "pegote")
class TestInstagramCustomer(PegoteCase):
    """P4.4: el ID de Instagram une contacto, conversación y pedido."""

    def test_the_id_links_the_contact_the_conversation_and_the_order(self):
        self._accept(_notice(text="Hola"))
        conversation = self.env["pegote.conversacion"].search([("instagram_user_id", "=", "1789")])
        partner = conversation.partner_id
        self.assertEqual(partner.pegote_instagram_user_id, "1789")
        self.assertEqual(partner.name, "Cliente")
        self.assertFalse(conversation.order_id)
        partner.with_user(self.agent).read(["name", "pegote_instagram_user_id"])

        asked = tools.call(conversation.env, "datos_cliente", {}, conversation)
        self.assertEqual(asked["error"], "no_order")
        saved = tools.call(conversation.env, "guardar_pedido", {"size": "small", "monigotes": 1}, conversation)
        self.assertTrue(saved["ok"])
        order = conversation.order_id
        self.assertEqual(order.partner_id, partner)
        self.assertEqual(order.pegote_channel, "instagram")
        self.assertEqual(order.pegote_instagram_user_id, "1789")
        self.assertEqual(self.env["res.partner"].search_count([("pegote_instagram_user_id", "=", "1789")]), 1)

        asked = tools.call(conversation.env, "datos_cliente", {}, conversation)
        self.assertIn("¿Cómo te llamas?", asked["message"])
        named = tools.call(conversation.env, "datos_cliente", {"name": "Ana López"}, conversation)
        self.assertIn("dirección de envío", named["message"])
        self.assertEqual(partner.name, "Ana López")
        self.assertEqual(partner.pegote_instagram_user_id, "1789")
        self.assertEqual(order.partner_id, partner)

        self._accept(_notice(mid="m-2", text="Sigo siendo yo"))
        self.assertEqual(conversation.partner_id, partner)
        self.assertEqual(self.env["pegote.conversacion"].search_count([("instagram_user_id", "=", "1789")]), 1)
        self.assertEqual(self.env["res.partner"].search_count([("pegote_instagram_user_id", "=", "1789")]), 1)

    def test_a_contact_already_on_the_conversation_keeps_the_name_and_takes_the_id(self):
        known = self.env["res.partner"].create({"name": "Ana ya conocida"})
        conversation = self.env["pegote.conversacion"].create(
            {
                "name": "Instagram 1789",
                "channel": "instagram",
                "instagram_user_id": "1789",
                "partner_id": known.id,
            }
        )
        self._accept(_notice())
        self.assertEqual(conversation.partner_id, known)
        self.assertEqual(known.name, "Ana ya conocida")
        self.assertEqual(known.pegote_instagram_user_id, "1789")
        self.assertEqual(self.env["res.partner"].search_count([("pegote_instagram_user_id", "=", "1789")]), 1)

    def test_a_conversation_without_a_contact_receives_one(self):
        conversation = self.env["pegote.conversacion"].create(
            {"name": "Instagram 1789", "channel": "instagram", "instagram_user_id": "1789"}
        )
        self._accept(_notice())
        self.assertEqual(conversation.partner_id.pegote_instagram_user_id, "1789")
        self.assertEqual(conversation.partner_id.name, "Cliente")
        self.assertEqual(self.env["res.partner"].search_count([("pegote_instagram_user_id", "=", "1789")]), 1)

    def test_an_order_without_a_contact_uses_the_same_instagram_id(self):
        conversation = self.env["pegote.conversacion"].create(
            {"name": "Instagram 1789", "channel": "instagram", "instagram_user_id": "1789"}
        )
        saved = tools.call(conversation.env, "guardar_pedido", {"size": "small", "monigotes": 1}, conversation)
        self.assertTrue(saved["ok"])
        self.assertEqual(conversation.partner_id, conversation.order_id.partner_id)
        self.assertEqual(conversation.partner_id.pegote_instagram_user_id, "1789")
        self.assertEqual(conversation.order_id.pegote_channel, "instagram")

    def test_the_same_instagram_id_cannot_belong_to_two_contacts(self):
        self.env["res.partner"].create({"name": "Uno", "pegote_instagram_user_id": "ig-unico"})
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError), self.env.cr.savepoint():
            self.env["res.partner"].create({"name": "Dos", "pegote_instagram_user_id": "ig-unico"})
            self.env.flush_all()

    def _accept(self, payload):
        raw = _raw(payload)
        with patch.dict(os.environ, {instagram.APP_SECRET_ENV: SECRET, instagram.VERIFY_TOKEN_ENV: TOKEN}):
            with patch("odoo.addons.pegote_art.models.pegote_conversacion.reply"):
                instagram.accept(self.env, raw)


@tagged("post_install", "-at_install", "pegote")
class TestInstagramWebhookHttp(HttpCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._previous = {
            instagram.APP_SECRET_ENV: os.environ.get(instagram.APP_SECRET_ENV),
            instagram.VERIFY_TOKEN_ENV: os.environ.get(instagram.VERIFY_TOKEN_ENV),
        }
        os.environ[instagram.APP_SECRET_ENV] = SECRET
        os.environ[instagram.VERIFY_TOKEN_ENV] = TOKEN

    def setUp(self):
        super().setUp()
        # Sin sesión, y con varias bases pegote_*, Odoo no elige ninguna y el aviso da 404.
        self.authenticate(None, None)
        patcher = patch.dict(os.environ, {instagram.ACCESS_TOKEN_ENV: ""})
        patcher.start()
        self.addCleanup(patcher.stop)

    @classmethod
    def tearDownClass(cls):
        for key, value in cls._previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        super().tearDownClass()

    def _stored(self, mid):
        with self.registry.cursor() as cursor:
            env = api.Environment(cursor, SUPERUSER_ID, {})
            return bool(env["pegote.instagram.evento"].search_count([("mid", "=", mid)]))

    def test_http_verifies_saves_and_answers_only_afterwards(self):
        ok = self.url_open(
            "/pegote/instagram/webhook",
            params={"hub.mode": "subscribe", "hub.verify_token": TOKEN, "hub.challenge": "1158201444"},
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(ok.text, "1158201444")
        self.assertNotIn("odoo", ok.text.lower())
        denied = self.url_open(
            "/pegote/instagram/webhook",
            params={"hub.mode": "subscribe", "hub.verify_token": "no", "hub.challenge": "1"},
        )
        self.assertEqual(denied.status_code, 403)

        raw = _raw(_notice(mid="http-1", sender="3000", text="¿Cuánto cuesta?"))
        headers = {"Content-Type": "application/json", "X-Hub-Signature-256": _sign(raw)}
        bad = self.url_open(
            "/pegote/instagram/webhook", data=raw, headers={**headers, "X-Hub-Signature-256": "sha256=00"}
        )
        self.assertEqual(bad.status_code, 403)
        self.assertFalse(self._stored("http-1"))
        first = self.url_open("/pegote/instagram/webhook", data=raw, headers=headers)
        again = self.url_open("/pegote/instagram/webhook", data=raw, headers=headers)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(again.status_code, 200)
        self.assertNotIn("odoo", first.text.lower())

        with self.registry.cursor() as cursor:
            env = api.Environment(cursor, SUPERUSER_ID, {})
            event = env["pegote.instagram.evento"].search([("mid", "=", "http-1")])
            self.assertEqual(len(event), 1)
            self.assertEqual(event.conversation_id.partner_id.pegote_instagram_user_id, "3000")
            self.assertFalse(event.conversation_id.order_id)
            self.assertEqual(event.conversation_id.message_ids.mapped("role"), ["customer"])
            env["pegote.instagram.evento"]._cron_pegote_instagram_reply()
            self.assertEqual(event.state, "done")
            self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)
            cursor.commit()
