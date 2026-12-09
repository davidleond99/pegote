"""Envío a Instagram (P4.5): texto, tabla de precios, ventana de 24 h y HUMAN_AGENT.

Ningún test llama a Meta. La hora del cliente se mueve a mano para salir de la ventana.
"""

import json
import os
import urllib.error
from datetime import timedelta
from unittest.mock import Mock, patch

from odoo import fields
from odoo.tests import tagged

from odoo.addons.pegote_art.services import engine, instagram

from .common import PegoteCase
from .test_instagram_webhook import SECRET, TOKEN, _notice, _raw, _sign

PUBLIC = "https://pegote.example"
TABLE = PUBLIC + instagram.PRICE_TABLE_PATH


def _response(message_id="out-1"):
    response = Mock()
    response.read.return_value = json.dumps({"message_id": message_id}).encode()
    response.__enter__ = lambda *args: response
    response.__exit__ = lambda *args: False
    return response


def _bodies(opened):
    found = []
    for call in opened.call_args_list:
        request = call.args[0]
        found.append(
            {
                "url": request.full_url,
                "authorization": request.get_header("Authorization"),
                "body": json.loads(request.data),
            }
        )
    return found


@tagged("post_install", "-at_install", "pegote")
class TestInstagramSend(PegoteCase):
    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("web.base.url", PUBLIC)

    def _accept(self, payload):
        raw = _raw(payload)
        with patch.dict(os.environ, {instagram.APP_SECRET_ENV: SECRET, instagram.VERIFY_TOKEN_ENV: TOKEN}):
            self.assertTrue(instagram.signature_ok(raw, _sign(raw, SECRET)))
            with patch("odoo.addons.pegote_art.models.pegote_conversacion.reply") as reply:
                reply.return_value = engine.PENDING_REPLY
                instagram.accept(self.env, raw)
        return self.env["pegote.instagram.evento"].search([], order="id desc", limit=1)

    def _token(self):
        return patch.dict(os.environ, {instagram.ACCESS_TOKEN_ENV: "pagina-prueba"})

    def test_the_window_closes_at_twenty_four_hours_and_seven_days(self):
        now = fields.Datetime.to_datetime("2026-12-09 12:00:00")
        cases = (
            (now - timedelta(hours=24), False, "response"),
            (now - timedelta(hours=24, seconds=1), False, None),
            (now - timedelta(hours=25), True, "human_agent"),
            (now - timedelta(days=7), True, "human_agent"),
            (now - timedelta(days=7, seconds=1), True, None),
            (now + timedelta(minutes=5), False, "response"),
            (None, True, None),
        )
        for last_at, human, expected in cases:
            with self.subTest(last_at=last_at, human=human):
                self.assertEqual(instagram.delivery_mode(last_at, now, human), expected)

    def test_inside_the_day_sends_the_text_and_the_price_table(self):
        event = self._accept(_notice(text="¿Cuánto cuesta?"))
        answers = patch("urllib.request.urlopen", side_effect=[_response("texto"), _response("tabla")])
        with self._token(), answers as opened:
            event._cron_pegote_instagram_reply()
        sent = _bodies(opened)
        self.assertEqual(event.state, "done")
        self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)
        self.assertEqual(len(sent), 2)
        self.assertTrue(all(item["url"] == instagram._GRAPH_URL for item in sent))
        self.assertTrue(all(item["authorization"] == "Bearer pagina-prueba" for item in sent))
        self.assertNotIn("pagina-prueba", sent[0]["url"])
        text, table = sent
        self.assertEqual(text["body"]["messaging_type"], "RESPONSE")
        self.assertNotIn("tag", text["body"])
        self.assertEqual(text["body"]["recipient"]["id"], "1789")
        self.assertEqual(text["body"]["message"]["text"], engine.PENDING_REPLY)
        self.assertEqual(table["body"]["message"]["attachment"]["payload"]["url"], TABLE)
        self.assertTrue(event.conversation_id.instagram_table_sent)
        self.assertNotIn("Odoo", engine.PENDING_REPLY)

    def test_the_table_goes_out_once(self):
        first = self._accept(_notice(mid="m-1", text="Hola"))
        with self._token(), patch("urllib.request.urlopen", side_effect=[_response(), _response()]):
            first._cron_pegote_instagram_reply()
        second = self._accept(_notice(mid="m-2", text="Y el marco"))
        with self._token(), patch("urllib.request.urlopen", return_value=_response()) as opened:
            second._cron_pegote_instagram_reply()
        sent = _bodies(opened)
        self.assertEqual(len(sent), 1)
        self.assertIn("text", sent[0]["body"]["message"])
        self.assertTrue(second.conversation_id.instagram_table_sent)

    def test_the_bot_stays_quiet_after_twenty_four_hours(self):
        event = self._accept(_notice())
        event.conversation_id.instagram_customer_at = fields.Datetime.now() - timedelta(hours=25)
        with self._token(), patch("urllib.request.urlopen") as opened:
            event._cron_pegote_instagram_reply()
        opened.assert_not_called()
        self.assertEqual(event.state, "done")
        self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)
        self.assertFalse(event.conversation_id.instagram_table_sent)

    def test_a_person_uses_human_agent_until_seven_days(self):
        conversation = self.env["pegote.conversacion"].create(
            {
                "name": "Instagram 1789",
                "channel": "instagram",
                "instagram_user_id": "1789",
                "instagram_customer_at": fields.Datetime.now() - timedelta(hours=25),
            }
        )
        with self._token(), patch("urllib.request.urlopen", return_value=_response()) as opened:
            sent = instagram.deliver(self.env, conversation, "Te escribo yo", human=True)
        self.assertEqual(sent, ["text"])
        body = _bodies(opened)[0]["body"]
        self.assertEqual(body["messaging_type"], "MESSAGE_TAG")
        self.assertEqual(body["tag"], "HUMAN_AGENT")
        self.assertEqual(body["message"]["text"], "Te escribo yo")
        self.assertFalse(conversation.instagram_table_sent)

        conversation.instagram_customer_at = fields.Datetime.now() - timedelta(minutes=10)
        with self._token(), patch("urllib.request.urlopen", return_value=_response()) as opened:
            instagram.deliver(self.env, conversation, "Sigo dentro del día", human=True)
        early = _bodies(opened)[0]["body"]
        self.assertEqual(early["messaging_type"], "RESPONSE")
        self.assertNotIn("tag", early)

        conversation.instagram_customer_at = fields.Datetime.now() - timedelta(days=7, seconds=1)
        with self._token(), patch("urllib.request.urlopen") as opened:
            self.assertEqual(instagram.deliver(self.env, conversation, "Ya es tarde", human=True), [])
        opened.assert_not_called()

    def test_without_a_token_the_reply_stays_and_nothing_goes_out(self):
        event = self._accept(_notice())
        with patch.dict(os.environ, {instagram.ACCESS_TOKEN_ENV: ""}), patch("urllib.request.urlopen") as opened:
            event._cron_pegote_instagram_reply()
        opened.assert_not_called()
        self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)
        self.assertFalse(event.conversation_id.instagram_table_sent)

    def test_a_local_address_does_not_send_the_table(self):
        self.env["ir.config_parameter"].sudo().set_param("web.base.url", "http://localhost:8069")
        event = self._accept(_notice())
        with self._token(), patch("urllib.request.urlopen", return_value=_response()) as opened:
            event._cron_pegote_instagram_reply()
        sent = _bodies(opened)
        self.assertEqual(len(sent), 1)
        self.assertIn("text", sent[0]["body"]["message"])
        self.assertFalse(event.conversation_id.instagram_table_sent)

    def test_the_simulator_does_not_send(self):
        conversation = self.env["pegote.conversacion"].create({"name": "Prueba"})
        with self._token(), patch("urllib.request.urlopen") as opened:
            self.assertEqual(instagram.deliver(self.env, conversation, "Hola"), [])
        opened.assert_not_called()

    def test_a_failed_post_keeps_the_reply(self):
        event = self._accept(_notice())
        with self._token(), patch("urllib.request.urlopen", side_effect=urllib.error.URLError("caido")):
            event._cron_pegote_instagram_reply()
        self.assertEqual(event.state, "done")
        self.assertEqual(event.conversation_id.message_ids[-1].body, engine.PENDING_REPLY)
        self.assertFalse(event.conversation_id.instagram_table_sent)
