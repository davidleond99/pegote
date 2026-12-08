"""Llamada al modelo (P3.10), con un cliente falso: aquí no se llama a la API.

El modelo pide herramientas y el código las ejecuta. Su texto no llega al
cliente si nombra el software o da un importe, una fecha o una semana que no
ha salido de las herramientas. Si algo falla, el cliente recibe un texto fijo
y la conversación pasa a una persona.
"""

import os
from types import SimpleNamespace
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.pegote_art.services import engine, escalation, llm

from .common import PegoteCase


def text(body):
    return SimpleNamespace(type="text", text=body)


def tool_use(name, arguments, call_id="toolu_1"):
    return SimpleNamespace(type="tool_use", id=call_id, name=name, input=arguments)


def answer(*blocks, stop="end_turn"):
    return SimpleNamespace(stop_reason=stop, content=list(blocks))


class FakeClient:
    """Devuelve las respuestas guionizadas y guarda lo que se le pidió."""

    def __init__(self, *responses, error=None):
        self.responses = list(responses)
        self.error = error
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.requests.append({**request, "messages": list(request["messages"])})
        if self.error:
            raise self.error
        if not self.responses:
            return answer(tool_use("estado_pedido", {}, call_id=f"toolu_{len(self.requests)}"), stop="tool_use")
        return self.responses.pop(0)


@tagged("post_install", "-at_install", "pegote")
class TestLlm(PegoteCase):
    def _conversation(self, *customer_lines):
        conversation = self.env["pegote.conversacion"].with_user(self.agent).create({"name": "Prueba P3.10"})
        for line in customer_lines:
            self.env["pegote.mensaje"].create({"conversation_id": conversation.id, "role": "customer", "body": line})
        return conversation

    def test_without_key_or_inside_tests_the_model_is_not_called(self):
        with patch.dict(os.environ, {llm.API_KEY_ENV: "", llm.EVAL_ENV: ""}):
            self.assertFalse(llm.configured())
        with patch.dict(os.environ, {llm.API_KEY_ENV: "sk-ant-test", llm.EVAL_ENV: ""}):
            self.assertFalse(llm.configured(), "La suite normal no gasta llamadas aunque haya clave.")
        with patch.dict(os.environ, {llm.API_KEY_ENV: "sk-ant-test", llm.EVAL_ENV: "1"}):
            self.assertTrue(llm.configured())
        conversation = self._conversation()
        with patch.dict(os.environ, {llm.API_KEY_ENV: "", llm.EVAL_ENV: ""}):
            conversation.post_customer_text("Hola")
        self.assertEqual(conversation.message_ids[-1].body, engine.PENDING_REPLY)

    def test_tool_loop_answers_with_the_calculated_price(self):
        conversation = self._conversation("¿Cuánto cuesta un mediano con 2 monigotes?")
        expected = llm.tools.call(self.env, "precio", {"size": "medium", "monigotes": 2})["total"]
        amount = f"{expected:.0f}" if float(expected).is_integer() else f"{expected:.2f}".replace(".", ",")
        client = FakeClient(
            answer(tool_use("precio", {"size": "medium", "monigotes": 2}), stop="tool_use"),
            answer(text(f"Un Mediano con 2 monigotes sale por {amount} €. ¿Te cuento las semanas libres?")),
        )
        result = llm.respond(conversation, client=client)
        self.assertIsNone(result.failure)
        self.assertIn(f"{amount} €", result.text)
        self.assertEqual([step["name"] for step in result.trace], ["precio"])

        first, second = client.requests
        self.assertEqual(first["model"], llm.DEFAULT_MODEL)
        self.assertEqual(first["output_config"], {"effort": llm.DEFAULT_EFFORT})
        self.assertEqual(first["betas"], [llm.FALLBACK_BETA])
        self.assertEqual(first["fallbacks"], "default")
        self.assertIn("estado_pedido", first["system"])
        self.assertNotIn("Odoo", first["system"])
        names = {tool["name"] for tool in first["tools"]}
        self.assertEqual(names, set(llm.tools.TOOL_NAMES))
        for tool in first["tools"]:
            self.assertEqual(tool["input_schema"]["type"], "object")
            self.assertFalse(tool["input_schema"]["additionalProperties"])
        self.assertEqual(first["messages"], [{"role": "user", "content": "¿Cuánto cuesta un mediano con 2 monigotes?"}])
        self.assertEqual(second["messages"][1]["role"], "assistant")
        tool_result = second["messages"][2]["content"][0]
        self.assertEqual(tool_result["type"], "tool_result")
        self.assertEqual(tool_result["tool_use_id"], "toolu_1")
        self.assertFalse(conversation.handed_off)

    @mute_logger("odoo.addons.pegote_art.services.llm")
    def test_invented_price_or_software_name_never_reaches_the_customer(self):
        for reply, reason in (
            ("Te sale por 199 €.", "guard:amount"),
            ("Lo llevamos con Odoo.", "guard:software"),
            ("Lo pintamos el 3 de marzo.", "guard:date"),
            ("Te lo reservo para la semana 7.", "guard:week"),
        ):
            with self.subTest(reason=reason):
                conversation = self._conversation("Hola")
                result = llm.respond(conversation, client=FakeClient(answer(text(reply))))
                self.assertEqual(result.failure, reason)
                self.assertEqual(result.text, llm.ERROR_MESSAGE)
                self.assertTrue(conversation.handed_off)
                self.assertIn("El asistente no pudo responder", conversation.handoff_reason)

    @mute_logger("odoo.addons.pegote_art.services.llm")
    def test_refusal_errors_and_loops_hand_off(self):
        cases = (
            (FakeClient(answer(stop="refusal")), "refusal"),
            (FakeClient(error=RuntimeError("sin red")), "error:RuntimeError"),
            (FakeClient(), "too_many_rounds"),
            (FakeClient(answer(stop="max_tokens")), "max_tokens"),
        )
        for client, reason in cases:
            with self.subTest(reason=reason):
                conversation = self._conversation("Hola")
                self._call_order(conversation)
                result = llm.respond(conversation, client=client)
                self.assertEqual(result.failure, reason)
                self.assertEqual(result.text, llm.ERROR_MESSAGE)
                self.assertTrue(conversation.handed_off)
                self.assertTrue(self._activities(conversation.order_id, "pegote_art.mail_activity_type_handoff"))

    def test_known_weeks_dates_and_amounts_are_allowed(self):
        week = self._week(capacity=2)
        trace = [
            {
                "name": "disponibilidad",
                "input": {},
                "output": {"ok": True, "weeks": [{"name": week.name, "date_start": str(week.date_start), "free": 2}]},
            }
        ]
        start, end = week.date_start, week.date_end
        months = llm._MONTHS
        reply = f"Tengo hueco del {start.day} al {end.day} de {months[end.month - 1]}."
        if start.month != end.month:
            reply = f"Tengo hueco hasta el {end.day} de {months[end.month - 1]}."
        self.assertIsNone(llm.check_reply(reply, trace))
        number = start.isocalendar()[1]
        self.assertIsNone(llm.check_reply(f"Sería la semana {number}.", trace))
        self.assertEqual(llm.check_reply("Sería la semana 99.", trace), "week")
        priced = [{"name": "precio", "input": {}, "output": {"total": 265.0}}]
        self.assertIsNone(llm.check_reply("Sale por 265 €, o 265,00 euros.", priced))
        self.assertEqual(llm.check_reply("Con descuento, 200 €.", priced), "amount")

        conversation = self._conversation("Me dijisteis que eran 265 €")
        self.assertIsNone(llm.check_reply("Sí, 265 € como te dijimos.", [], conversation))

    def test_history_is_text_only_and_starts_with_the_customer(self):
        conversation = self._conversation()
        create = self.env["pegote.mensaje"].create
        create({"conversation_id": conversation.id, "role": "assistant", "body": "Bienvenida"})
        create({"conversation_id": conversation.id, "role": "customer", "body": "Hola"})
        create({"conversation_id": conversation.id, "role": "customer", "body": "¿Estás?"})
        create({"conversation_id": conversation.id, "role": "assistant", "body": "Sí"})
        self.assertEqual(
            llm.history(conversation),
            [{"role": "user", "content": "Hola\n\n¿Estás?"}, {"role": "assistant", "content": "Sí"}],
        )
        self.assertEqual(llm.respond(conversation, client=FakeClient()).text, "", "Sin mensaje nuevo, no contesta.")

    def test_settings_and_post_customer_text_with_the_model(self):
        params = self.env["ir.config_parameter"].sudo()
        params.set_param(llm.EFFORT_PARAM, "máximo")
        self.assertEqual(llm.settings(self.env), (llm.DEFAULT_MODEL, llm.DEFAULT_EFFORT))
        params.set_param(llm.MODEL_PARAM, "claude-sonnet-5-5")
        params.set_param(llm.EFFORT_PARAM, "low")
        self.assertEqual(llm.settings(self.env), ("claude-sonnet-5-5", "low"))

        conversation = self._conversation()
        client = FakeClient(answer(text("¡Hola! ¿Qué cuadro te gustaría?")))
        with (
            patch.object(llm, "configured", return_value=True),
            patch.object(llm, "make_client", return_value=client),
        ):
            conversation.post_customer_text("Hola")
        self.assertEqual(conversation.message_ids[-1].body, "¡Hola! ¿Qué cuadro te gustaría?")
        self.assertEqual(client.requests[0]["model"], "claude-sonnet-5-5")

    def test_error_reason_is_always_escalated(self):
        self.prompt = self.env["pegote.prompt"]._current()
        self.prompt.write({escalation.CASE_FIELDS[code]: False for code, _label in escalation.CASES})
        self.assertTrue(escalation.enabled(self.env, "assistant_error"))

    def test_battery_is_well_formed(self):
        from .eval_scenarios import SCENARIOS
        from .test_conversation_eval import SETUPS

        self.assertGreaterEqual(len(SCENARIOS), 30)
        names = [scenario["name"] for scenario in SCENARIOS]
        self.assertEqual(len(names), len(set(names)), "Nombres repetidos.")
        allowed = {"name", "turns", "setup", "tools", "no_tools", "handed_off", "says", "not_says", "silent"}
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario["name"]):
                self.assertLessEqual(set(scenario), allowed)
                self.assertTrue(scenario["turns"])
                self.assertIn(scenario.get("setup") or "full_weeks", SETUPS)
                self.assertLessEqual(set(scenario.get("tools", [])), set(llm.tools.TOOL_NAMES))

    def _call_order(self, conversation):
        llm.tools.call(conversation.env, "guardar_pedido", {"size": "small"}, conversation)
