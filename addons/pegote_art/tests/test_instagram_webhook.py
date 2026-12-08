"""Webhook de Instagram (P4.2): firma, sin duplicados, guarda y responde antes de que conteste el asistente."""

import hashlib
import hmac
import json
import os
from unittest.mock import patch

from odoo import SUPERUSER_ID, api
from odoo.tests import HttpCase, tagged

from odoo.addons.pegote_art.services import engine, instagram

from .common import PegoteCase

SECRET = "secreto-prueba"
TOKEN = "token-prueba"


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
    def _accept(self, payload, secret=SECRET):
        raw = _raw(payload)
        with patch.dict(os.environ, {instagram.APP_SECRET_ENV: secret, instagram.VERIFY_TOKEN_ENV: TOKEN}):
            self.assertTrue(instagram.signature_ok(raw, _sign(raw, secret)))
            with patch("odoo.addons.pegote_art.models.pegote_conversacion.reply") as reply:
                instagram.accept(self.env, raw)
                reply.assert_not_called()
        return raw

    def test_rejects_a_bad_signature_and_keeps_nothing(self):
        raw = _raw(_notice())
        with patch.dict(os.environ, {instagram.APP_SECRET_ENV: SECRET}):
            self.assertFalse(instagram.signature_ok(raw, _sign(raw, "otro")))
            self.assertFalse(instagram.signature_ok(raw, ""))
        with patch.dict(os.environ, {instagram.APP_SECRET_ENV: ""}):
            self.assertFalse(instagram.signature_ok(raw, _sign(raw)))
        self.assertFalse(self.env["pegote.instagram.evento"].search([]))

    def test_saves_text_without_answering_and_ignores_the_replay(self):
        self._accept(_notice())
        event = self.env["pegote.instagram.evento"].search([])
        self.assertEqual(event.state, "pending")
        self.assertEqual(event.conversation_id.channel, "instagram")
        self.assertEqual(event.conversation_id.instagram_user_id, "1789")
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

    def test_echo_other_object_and_photo_do_not_wake_the_assistant(self):
        self._accept(_notice(mid="eco", echo=True, text="Lo enviamos nosotros"))
        self._accept(_notice(mid="pagina", kind="page", text="No es Instagram"))
        photo = _notice(
            mid="foto",
            text="",
            attachments=[{"type": "image", "payload": {"url": "https://cdn.example/foto.jpg"}}],
        )
        self._accept(photo)
        event = self.env["pegote.instagram.evento"].search([])
        self.assertEqual(event.mid, "foto")
        self.assertEqual(event.state, "waiting_media")
        self.assertTrue(event.has_media)
        self.assertIn("foto.jpg", event.media)
        self.assertFalse(event.conversation_id.message_ids)
        event._cron_pegote_instagram_reply()
        self.assertEqual(event.state, "waiting_media")
        self.assertFalse(event.conversation_id.message_ids)

    def test_text_with_a_photo_is_answered_and_the_file_stays_for_later(self):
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
        self.assertEqual(event.conversation_id.message_ids.body, "Mira")
        event._cron_pegote_instagram_reply()
        self.assertEqual(event.state, "done")
        self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)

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
            self.assertEqual(event.conversation_id.message_ids.mapped("role"), ["customer"])
            env["pegote.instagram.evento"]._cron_pegote_instagram_reply()
            self.assertEqual(event.state, "done")
            self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)
            cursor.commit()
