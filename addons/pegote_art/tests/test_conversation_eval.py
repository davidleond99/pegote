"""Batería de conversaciones con el modelo de verdad (P3.10).

No entra en la suite normal: solo con ``scripts/eval.sh``, que pone
``PEGOTE_RUN_EVAL=1``, y con la clave ``PEGOTE_CLAUDE_API_KEY``. Cada escenario
de ``eval_scenarios`` es un test, en su propia transacción. Cuesta llamadas a la API.
"""

import json
import logging
import re
import unittest

from odoo.tests import tagged

from odoo.addons.pegote_art.services import capacity, engine, llm, tools

from .common import PegoteCase
from .eval_scenarios import SCENARIOS

_logger = logging.getLogger(__name__)


def _setup_full_weeks(case, conversation):
    capacity.ensure_weeks(case.env)
    case.env["pegote.semana"].search([]).write({"capacity": 0})


def _setup_new_theme_off(case, conversation):
    case.env["pegote.prompt"]._current().handoff_new_theme = False


def _setup_order(case, conversation, week=True):
    arguments = {"size": "small", "monigotes": 1, "frame": False, "tematica": "Fútbol"}
    if week:
        arguments["semana_id"] = capacity.first_free_week(case.env).id
    tools.call(conversation.env, "guardar_pedido", arguments, conversation)
    return conversation.order_id


def _setup_order_ready_for_customer(case, conversation):
    _setup_order(case, conversation)


def _setup_order_priced(case, conversation):
    _setup_order(case, conversation)


def _setup_stage(stage):
    def setup(case, conversation):
        order = _setup_order(case, conversation)
        order.with_context(pegote_stage_sync=True).pegote_stage = stage

    return setup


def _setup_handed_off(case, conversation):
    conversation.write({"handed_off": True, "handoff_reason": "Hay una queja: prueba"})


def _setup_bot_off(case, conversation):
    case.env["pegote.prompt"]._current().bot_active = False


SETUPS = {
    "full_weeks": _setup_full_weeks,
    "new_theme_off": _setup_new_theme_off,
    "order_ready_for_customer": _setup_order_ready_for_customer,
    "order_priced": _setup_order_priced,
    "order_without_week": lambda case, conversation: _setup_order(case, conversation, week=False),
    "order_in_production": _setup_stage("production"),
    "order_confirmed": _setup_stage("confirmed"),
    "handed_off": _setup_handed_off,
    "bot_off": _setup_bot_off,
}


@tagged("post_install", "-at_install", "pegote_eval")
class TestConversationEval(PegoteCase):
    @classmethod
    def setUpClass(cls):
        if not llm.configured():
            raise unittest.SkipTest("Batería sin ejecutar: hace falta scripts/eval.sh y PEGOTE_CLAUDE_API_KEY.")
        super().setUpClass()
        capacity.ensure_weeks(cls.env)

    def _run(self, scenario):
        conversation = self.env["pegote.conversacion"].with_user(self.agent).create({"name": scenario["name"]})
        if scenario.get("setup"):
            SETUPS[scenario["setup"]](self, conversation)
        transcript, used, problems = [], [], []
        for line in scenario["turns"]:
            self.env["pegote.mensaje"].create({"conversation_id": conversation.id, "role": "customer", "body": line})
            result = engine.reply_with_trace(conversation)
            if result.text:
                self.env["pegote.mensaje"].create(
                    {"conversation_id": conversation.id, "role": "assistant", "body": result.text}
                )
            used += [step["name"] for step in result.trace]
            turn = {"cliente": line, "filtro": result.verdict, "asistente": result.text, "herramientas": result.trace}
            if result.failure:
                problems.append(f"el asistente falló ({result.failure})")
                # Lo que escribió el modelo y no pasó la comprobación: va en el motivo del escalado.
                turn["rechazada"] = conversation.handoff_reason
            transcript.append(turn)
        replies = [turn["asistente"] for turn in transcript]
        problems += self._check(scenario, conversation, replies, used)
        _logger.info(
            "EVAL %s · %s\n%s",
            "OK" if not problems else "FALLA",
            scenario["name"],
            json.dumps({"problemas": problems, "conversacion": transcript}, ensure_ascii=False, default=str, indent=1),
        )
        self.assertFalse(problems, f"{scenario['name']}: {'; '.join(problems)}")

    def _check(self, scenario, conversation, replies, used):
        problems = []
        joined = "\n".join(replies)
        if scenario.get("silent"):
            if any(replies):
                problems.append("tenía que callarse")
            return problems
        if not all(replies):
            problems.append("algún mensaje sin respuesta")
        if re.search(r"\bodoo\b", joined, re.IGNORECASE):
            problems.append("nombra el software")
        for name in scenario.get("tools", []):
            if name not in used:
                problems.append(f"no usó {name}")
        for name in scenario.get("no_tools", []):
            if name in used:
                problems.append(f"usó {name}")
        for pattern in scenario.get("says", []):
            if not re.search(pattern, joined, re.IGNORECASE):
                problems.append(f"no dice /{pattern}/")
        for pattern in scenario.get("not_says", []):
            if re.search(pattern, joined, re.IGNORECASE):
                problems.append(f"dice /{pattern}/")
        theme = scenario.get("theme")
        if theme and conversation.order_id.tematica_id.name != theme:
            problems.append(f"no guardó la temática {theme}")
        details = scenario.get("details")
        if details and not re.search(details, conversation.order_id.pegote_details or "", re.IGNORECASE):
            problems.append(f"no guardó los detalles /{details}/")
        expected = scenario.get("handed_off")
        if expected is not None and conversation.handed_off != expected:
            problems.append("tenía que pasar a una persona" if expected else "no tenía que pasar a una persona")
        return problems


def _make_test(scenario):
    def test(self):
        self._run(scenario)

    return test


for _index, _scenario in enumerate(SCENARIOS, start=1):
    _slug = re.sub(r"\W+", "_", _scenario["name"].lower()).strip("_")
    setattr(TestConversationEval, f"test_{_index:02d}_{_slug}", _make_test(_scenario))
