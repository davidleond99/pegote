"""Batería de reglas del modelo (P1.7): campos obligatorios, etapas y permisos por rol.

Cada bloque fija un contrato en una tabla (qué es obligatorio, qué transiciones existen,
qué puede hacer cada rol en cada modelo) y lo comprueba entero. Un modelo nuevo
entra en estas tablas. Un cambio de modelo,
de seguridad o de flujo que rompa el contrato tiene que tocar también estas tablas.
"""

from collections import deque
from datetime import date
from itertools import pairwise

from lxml import etree
from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.pegote_art.models.sale_order import (
    PEGOTE_NON_CANCELLABLE_STAGES,
    PEGOTE_PRE_CONFIRM_STAGES,
    PEGOTE_STAGE_ORDER,
    PEGOTE_STAGE_TRANSITIONS,
    PEGOTE_STAGES,
)

# --- Contratos -----------------------------------------------------------------------

# Campos de Pegote (y los estándar imprescindibles) → ¿obligatorio?
REQUIRED_FIELDS = {
    "sale.order": {
        "partner_id": True,
        "pegote_size": False,  # se conoce durante la conversación
        "tematica_id": False,  # sin temática = temática nueva, la atiende una persona
        "pegote_frame": False,
        "semana_id": False,  # se reserva al enviar el enlace de pago (P1.14)
        "conversation_phase": True,
        "pegote_channel": True,
        "pegote_stage": True,
    },
    "pegote.monigote": {
        "order_id": True,
        "name": False,
        "hair_color": False,
        "hair_type": False,
        "clothing": False,
        "accessories": False,
        "notes": False,
    },
    "pegote.tematica": {"name": True, "kind": True, "description": False},
    "pegote.tematica.elemento": {"name": True, "rule": True, "tematica_id": False, "note": False},
    "pegote.semana": {"date_start": True, "capacity": False, "blocked": False},
    "pegote.espera": {"semana_id": True, "order_id": True, "state": True, "note": False},
    "pegote.conversacion": {
        "name": True,
        "channel": True,
        "instagram_user_id": False,
        "instagram_customer_at": False,
        "instagram_table_sent": False,
        "scenario_id": False,
        "draft_body": False,
        "partner_id": False,
        "order_id": False,
        "handed_off": False,
        "handoff_reason": False,
        "assignee_id": False,
        "reply_body": False,
    },
    "pegote.instagram.evento": {
        "mid": True,
        "sender_id": True,
        "body": False,
        "has_media": False,
        "media": False,
        "state": True,
        "conversation_id": False,
    },
    "pegote.mensaje": {"conversation_id": True, "role": True, "body": True, "user_id": False},
    "pegote.escenario": {"name": True, "sequence": False, "active": False},
    "pegote.escenario.linea": {"escenario_id": True, "body": True, "sequence": False},
    "pegote.prompt": {"name": True, "tone": True, "signature": True, "instructions": True},
    "pegote.conocimiento": {"prompt_id": True, "name": True, "kind": True, "body": True, "sequence": False},
    "pegote.prompt.version": {
        "prompt_id": True,
        "number": True,
        "tone": True,
        "signature": True,
        "instructions": True,
        "knowledge_snapshot": True,
        "body": True,
        "user_id": False,
    },
}

# Rol → operaciones permitidas por modelo: r(ead) w(rite) c(reate) u(nlink).
# Los registros de prueba son de un cliente con portal y los lleva el agente.
ACCESS_MATRIX = {
    "sale.order": {
        "agent": "rwc",  # borrar pedidos: solo Administrador (permiso estándar de Ventas)
        "admin": "rwcu",
        "salesman": "c",  # sin rol Pegote solo ve sus propios pedidos
        "internal": "",
        "portal": "r",  # solo los suyos, y sin modificarlos
        "portal_other": "",
    },
    "pegote.monigote": {
        "agent": "rwcu",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.tematica": {
        "agent": "r",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.tematica.elemento": {
        "agent": "r",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.semana": {
        "agent": "r",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.espera": {
        "agent": "rwcu",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.conversacion": {
        "agent": "rwcu",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.mensaje": {
        "agent": "rwcu",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.instagram.evento": {
        "agent": "r",
        "admin": "r",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.escenario": {
        "agent": "rwcu",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.escenario.linea": {
        "agent": "rwcu",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.prompt": {
        "agent": "r",
        "admin": "rwc",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.conocimiento": {
        "agent": "r",
        "admin": "rwcu",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
    "pegote.prompt.version": {
        "agent": "r",
        "admin": "rc",
        "salesman": "",
        "internal": "",
        "portal": "",
        "portal_other": "",
    },
}
OPERATIONS = {"r": "read", "w": "write", "c": "create", "u": "unlink"}

STAGES = [code for code, _label in PEGOTE_STAGES]


@tagged("post_install", "-at_install", "pegote")
class TestModelRules(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.users = {
            "agent": new_test_user(cls.env, login="pegote_agente_p17", groups="pegote_art.group_pegote_agent"),
            "admin": new_test_user(cls.env, login="pegote_admin_p17", groups="pegote_art.group_pegote_admin"),
            "salesman": new_test_user(cls.env, login="vendedor_p17", groups="sales_team.group_sale_salesman"),
            "internal": new_test_user(cls.env, login="interno_p17", groups="base.group_user"),
            "portal": new_test_user(cls.env, login="portal_p17", groups="base.group_portal"),
            "portal_other": new_test_user(cls.env, login="portal_otro_p17", groups="base.group_portal"),
        }
        cls.agent = cls.users["agent"]
        cls.customer = cls.users["portal"].partner_id
        cls.product = cls.env["product.product"].create({"name": "Pegote Mediano P1.7", "list_price": 230.0})
        cls.tematica = cls.env["pegote.tematica"].create(
            {"name": "Pádel P1.7", "element_ids": [Command.create({"name": "Pala"})]}
        )
        cls.semana = cls.env["pegote.semana"].create({"date_start": date(2055, 5, 3), "capacity": 1000})
        cls.order = cls._new_order(
            user_id=cls.agent.id,
            tematica_id=cls.tematica.id,
            semana_id=cls.semana.id,
            monigote_ids=[Command.create({"name": "Lucía"})],
        )
        conversation = cls.env["pegote.conversacion"].create({"name": "Prueba P1.7"})
        scenario = cls.env["pegote.escenario"].create({"name": "Escenario P1.7"})
        prompt = cls.env.ref("pegote_art.prompt_pegote")
        cls.records = {
            "sale.order": cls.order,
            "pegote.monigote": cls.order.monigote_ids,
            "pegote.tematica": cls.tematica,
            "pegote.tematica.elemento": cls.tematica.element_ids,
            "pegote.semana": cls.semana,
            "pegote.espera": cls.env["pegote.espera"].create({"semana_id": cls.semana.id, "order_id": cls.order.id}),
            "pegote.conversacion": conversation,
            "pegote.mensaje": cls.env["pegote.mensaje"].create(
                {"conversation_id": conversation.id, "role": "customer", "body": "Hola"}
            ),
            "pegote.instagram.evento": cls.env["pegote.instagram.evento"].create(
                {"mid": "p17-mid", "sender_id": "ig-p17"}
            ),
            "pegote.escenario": scenario,
            "pegote.escenario.linea": cls.env["pegote.escenario.linea"].create(
                {"escenario_id": scenario.id, "body": "Hola"}
            ),
            "pegote.prompt": prompt,
            "pegote.conocimiento": cls.env.ref("pegote_art.conocimiento_que_es"),
            "pegote.prompt.version": prompt.published_version_id,
        }

    @classmethod
    def _new_order(cls, user=None, **values):
        model = cls.env["sale.order"].with_user(user) if user else cls.env["sale.order"]
        return model.create(
            {
                "partner_id": cls.customer.id,
                "semana_id": cls.semana.id,
                "order_line": [Command.create({"product_id": cls.product.id})],
                **values,
            }
        )

    # --- Campos obligatorios -------------------------------------------------------------

    def test_required_fields_contract(self):
        for model, fields in REQUIRED_FIELDS.items():
            for fname, required in fields.items():
                with self.subTest(model=model, field=fname):
                    self.assertEqual(self.env[model]._fields[fname].required, required)

    def _valid_values(self, model):
        """Valores mínimos válidos para crear un registro de cada modelo."""
        if model == "pegote.espera":
            week = self.env["pegote.semana"].search([("date_start", "=", date(2055, 5, 17))])
            week = week or self.env["pegote.semana"].create({"date_start": date(2055, 5, 17)})
            return {"semana_id": week.id, "order_id": self.order.id}
        if model == "pegote.mensaje":
            return {"conversation_id": self.records["pegote.conversacion"].id, "role": "customer", "body": "Hola"}
        if model == "pegote.instagram.evento":
            return {"mid": "p17-mid-nuevo", "sender_id": "ig-nuevo"}
        if model == "pegote.escenario.linea":
            return {"escenario_id": self.records["pegote.escenario"].id, "body": "Hola"}
        if model == "pegote.conocimiento":
            return {
                "prompt_id": self.records["pegote.prompt"].id,
                "name": "Pregunta P1.7",
                "kind": "faq",
                "body": "Se encarga por mensaje.",
            }
        if model == "pegote.prompt.version":
            return {
                "prompt_id": self.records["pegote.prompt"].id,
                "number": 900,
                "tone": "close",
                "signature": "Un abrazo",
                "instructions": "Responde con calma.",
                "knowledge_snapshot": [{"name": "Pregunta", "kind": "faq", "body": "Texto", "sequence": 10}],
                "body": "Responde con calma.",
            }
        return {
            "sale.order": {"partner_id": self.customer.id},
            "pegote.monigote": {"order_id": self.order.id},
            "pegote.tematica": {"name": "Golf P1.7"},
            "pegote.tematica.elemento": {"name": "Hoyo"},
            "pegote.semana": {"date_start": date(2055, 5, 10)},
            "pegote.conversacion": {"name": "Otra prueba P1.7"},
            "pegote.escenario": {"name": "Otro escenario P1.7"},
            "pegote.prompt": {
                "name": "Prompt P1.7",
                "tone": "neutral",
                "signature": "Hasta pronto",
                "instructions": "Responde con calma.",
            },
        }[model]

    def test_minimal_values_are_enough(self):
        for model in REQUIRED_FIELDS:
            with self.subTest(model=model):
                record = self.env[model].create(self._valid_values(model))
                record.flush_recordset()
                self.assertTrue(record.exists())

    def test_required_fields_cannot_be_empty_on_create(self):
        for model, fields in REQUIRED_FIELDS.items():
            for fname in (fname for fname, required in fields.items() if required):
                if (model, fname) == ("sale.order", "partner_id"):
                    continue  # lo comprueba el propio módulo de Ventas
                with self.subTest(model=model, field=fname):
                    values = {**self._valid_values(model), fname: False}
                    with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
                        self.env[model].create(values)
                        self.env.flush_all()

    def test_required_fields_cannot_be_emptied(self):
        for model, fields in REQUIRED_FIELDS.items():
            record = self.records[model][:1]
            for fname in (fname for fname, required in fields.items() if required):
                with self.subTest(model=model, field=fname):
                    with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
                        record.with_context(pegote_stage_sync=True).write({fname: False})
                        record.flush_recordset()

    # --- Grafo de etapas -----------------------------------------------------------------

    def test_transition_table_covers_every_stage(self):
        self.assertEqual(set(PEGOTE_STAGE_TRANSITIONS), set(STAGES))
        for current, targets in PEGOTE_STAGE_TRANSITIONS.items():
            with self.subTest(stage=current):
                self.assertLessEqual(targets, set(STAGES))
                self.assertNotIn(current, targets, "Quedarse en la misma etapa no es una transición")

    def _reachable_from(self, start):
        seen, queue = {start}, deque([start])
        while queue:
            for target in PEGOTE_STAGE_TRANSITIONS[queue.popleft()] - seen:
                seen.add(target)
                queue.append(target)
        return seen

    def test_every_stage_is_reachable_from_inquiry(self):
        self.assertEqual(self._reachable_from("inquiry"), set(STAGES))

    def test_every_open_order_can_still_close(self):
        self.assertEqual(PEGOTE_STAGE_TRANSITIONS["done"], set(), "«Cerrado» es la etapa final")
        for stage in set(STAGES) - {"done"}:
            with self.subTest(stage=stage):
                self.assertIn("done", self._reachable_from(stage))

    def test_cancellation_rules_match_table(self):
        for stage in set(STAGES) - {"cancelled"}:
            with self.subTest(stage=stage):
                cancellable = "cancelled" in PEGOTE_STAGE_TRANSITIONS[stage]
                self.assertEqual(cancellable, stage not in PEGOTE_NON_CANCELLABLE_STAGES)
        self.assertEqual(PEGOTE_STAGE_TRANSITIONS["cancelled"], {"inquiry"}, "Se reabre como consulta")

    def test_happy_path_moves_forward_one_step(self):
        for current, following in pairwise(PEGOTE_STAGE_ORDER):
            with self.subTest(stage=current):
                self.assertIn(following, PEGOTE_STAGE_TRANSITIONS[current])
        confirmed = PEGOTE_STAGE_ORDER.index("confirmed")
        self.assertEqual(PEGOTE_PRE_CONFIRM_STAGES, set(PEGOTE_STAGE_ORDER[:confirmed]))

    def test_no_going_back_after_confirmation(self):
        confirmed = PEGOTE_STAGE_ORDER.index("confirmed")
        for position, stage in enumerate(PEGOTE_STAGE_ORDER[confirmed:], start=confirmed):
            with self.subTest(stage=stage):
                earlier = set(PEGOTE_STAGE_ORDER[:position])
                self.assertFalse(PEGOTE_STAGE_TRANSITIONS[stage] & earlier)

    # --- Transiciones por rol ------------------------------------------------------------

    def test_team_walks_the_whole_lifecycle(self):
        for role in ("agent", "admin"):
            with self.subTest(role=role):
                user = self.users[role]
                order = self._new_order(user=user)
                for stage in PEGOTE_STAGE_ORDER[1:]:
                    order.with_user(user).pegote_stage = stage
                    self.assertEqual(order.pegote_stage, stage)
                self.assertEqual(order.state, "sale")

    def test_team_cancels_and_reopens(self):
        for role in ("agent", "admin"):
            with self.subTest(role=role):
                order = self._new_order(user=self.users[role]).with_user(self.users[role])
                order.pegote_stage = "cancelled"
                self.assertEqual(order.state, "cancel")
                order.pegote_stage = "inquiry"
                self.assertEqual(order.state, "draft")

    def test_others_cannot_change_stage(self):
        for role in ("salesman", "internal", "portal", "portal_other"):
            with self.subTest(role=role), self.assertRaises(AccessError):
                self.order.with_user(self.users[role]).write({"pegote_stage": "quote"})
        self.assertEqual(self.order.pegote_stage, "inquiry")

    def test_portal_cannot_confirm_by_stage(self):
        """El cliente confirma pagando (H2), no moviendo la etapa."""
        order = self._new_order(semana_id=self.semana.id)
        order.pegote_stage = "quote"
        order.pegote_stage = "pending_payment"
        with self.assertRaises(AccessError):
            order.with_user(self.users["portal"]).write({"pegote_stage": "confirmed"})
        self.assertEqual(order.pegote_stage, "pending_payment")
        self.assertEqual(order.state, "draft")

    def test_pegote_form_confirms_only_by_stage(self):
        """En el formulario de Pegote no está el «Confirmar» estándar: se saltaría la tabla de
        etapas y el hueco de la semana. A mano se confirma con la barra de etapas."""
        form = self.env.ref("pegote_art.view_order_form_pegote").id
        for role in ("agent", "admin"):
            with self.subTest(role=role):
                arch = etree.fromstring(self.order.with_user(self.users[role]).get_view(form)["arch"])
                buttons = arch.xpath("//header/button[@name='action_confirm']")
                self.assertTrue(buttons)
                self.assertTrue(all(button.get("invisible") == "1" for button in buttons))
                self.assertEqual(len(arch.xpath("//header/field[@name='pegote_stage']")), 1)

    # --- Permisos por rol ----------------------------------------------------------------

    def test_access_matrix(self):
        for model, roles in ACCESS_MATRIX.items():
            self.assertEqual(set(roles), set(self.users), f"Faltan roles en la matriz de {model}")
            for role, allowed in roles.items():
                user = self.users[role]
                for code, operation in OPERATIONS.items():
                    with self.subTest(model=model, role=role, operation=operation):
                        if operation == "create":
                            target = self.env[model].with_user(user).browse()
                        else:
                            target = self.records[model].with_user(user)
                        self.assertEqual(target.has_access(operation), code in allowed)

    def test_access_matrix_matches_real_operations(self):
        """La matriz se cumple también al operar, no solo al preguntar."""
        for role in ("agent", "salesman", "portal"):
            user = self.users[role]
            for model in ("sale.order", "pegote.monigote", "pegote.tematica"):
                record = self.records[model].with_user(user)
                with self.subTest(model=model, role=role, operation="read"):
                    if "r" in ACCESS_MATRIX[model][role]:
                        record.read(["display_name"])
                    else:
                        with self.assertRaises(AccessError):
                            record.read(["display_name"])

    def test_agent_sees_every_order(self):
        other = self._new_order(user_id=self.users["admin"].id)
        orders = self.env["sale.order"].with_user(self.agent).search([("id", "in", (self.order | other).ids)])
        self.assertEqual(orders, self.order | other)

    def test_salesman_sees_only_own_orders(self):
        salesman = self.users["salesman"]
        own = self._new_order(user_id=salesman.id)
        orders = self.env["sale.order"].with_user(salesman).search([("id", "in", (self.order | own).ids)])
        self.assertEqual(orders, own)

    def test_portal_sees_only_own_orders(self):
        other = self._new_order(partner_id=self.users["portal_other"].partner_id.id)
        both = self.order | other
        for role, expected in (("portal", self.order), ("portal_other", other)):
            with self.subTest(role=role):
                found = self.env["sale.order"].with_user(self.users[role]).search([("id", "in", both.ids)])
                self.assertEqual(found, expected)

    def test_portal_does_not_read_catalog_through_order(self):
        """El cliente ve su pedido, pero no el catálogo interno ni los monigotes por el ORM."""
        order = self.order.with_user(self.users["portal"])
        self.assertEqual(order.pegote_stage, "inquiry")
        with self.assertRaises(AccessError):
            order.monigote_ids.read(["name"])
        with self.assertRaises(AccessError):
            order.tematica_id.element_ids.read(["name"])
