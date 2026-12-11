from datetime import date

from psycopg2 import IntegrityError

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install", "pegote")
class TestPegoteOrder(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_p11", groups="pegote_art.group_pegote_agent")
        cls.admin = new_test_user(cls.env, login="pegote_admin_p11", groups="pegote_art.group_pegote_admin")
        cls.customer = cls.env["res.partner"].create({"name": "Cliente P1.1"})
        cls.tematica = cls.env["pegote.tematica"].create({"name": "Temática P1.1"})
        cls.semana = cls.env["pegote.semana"].create({"date_start": date(2055, 3, 15)})

    def _create_order(self, user=None, **values):
        order_model = self.env["sale.order"].with_user(user) if user else self.env["sale.order"]
        return order_model.create({"partner_id": self.customer.id, **values})

    # --- Valores por defecto ---------------------------------------------------------

    def test_defaults(self):
        order = self._create_order()
        self.assertFalse(order.pegote_size)
        self.assertFalse(order.tematica_id)
        self.assertFalse(order.pegote_frame)
        self.assertFalse(order.semana_id)
        self.assertEqual(order.conversation_phase, "information")
        self.assertEqual(order.pegote_channel, "manual")

    def test_required_fields_cannot_be_emptied(self):
        order = self._create_order()
        for field in ("conversation_phase", "pegote_channel"):
            with self.subTest(field=field), self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
                order.write({field: False})
                order.flush_recordset()

    # --- Campos del pedido -----------------------------------------------------------

    def test_full_pegote_order(self):
        order = self._create_order(
            user=self.agent,
            pegote_size="medium",
            tematica_id=self.tematica.id,
            pegote_frame=True,
            semana_id=self.semana.id,
            conversation_phase="availability",
            pegote_channel="instagram",
        )
        self.assertRecordValues(
            order,
            [
                {
                    "pegote_size": "medium",
                    "tematica_id": self.tematica.id,
                    "pegote_frame": True,
                    "semana_id": self.semana.id,
                    "conversation_phase": "availability",
                    "pegote_channel": "instagram",
                }
            ],
        )

    def test_selection_values(self):
        fields = self.env["sale.order"]._fields
        self.assertEqual(
            [key for key, _label in fields["pegote_size"].selection],
            ["small", "medium", "large", "large_plus", "custom"],
        )
        self.assertEqual(
            [key for key, _label in fields["conversation_phase"].selection],
            ["information", "availability", "customization", "quote", "payment", "confirmation"],
        )
        self.assertEqual(
            [key for key, _label in fields["pegote_channel"].selection],
            ["manual", "instagram"],
        )

    def test_invalid_selection_value(self):
        with self.assertRaises(ValueError):
            self._create_order(pegote_size="gigante")

    def _flush_tracking(self):
        """Fuerza el seguimiento pendiente (se escribe al confirmar la transacción)."""
        self.env.flush_all()
        self.env.cr.flush()

    def test_changes_are_tracked(self):
        order = self._create_order()
        self._flush_tracking()  # lo creado en la misma transacción no se sigue
        order.write(
            {
                "conversation_phase": "availability",
                "pegote_size": "large",
                "tematica_id": self.tematica.id,
                "semana_id": self.semana.id,
            }
        )
        self._flush_tracking()
        tracked = order.message_ids.tracking_value_ids.field_id.mapped("name")
        for field in ("conversation_phase", "pegote_size", "tematica_id", "semana_id"):
            self.assertIn(field, tracked)

    def test_linked_tematica_and_semana_cannot_be_deleted(self):
        self._create_order(tematica_id=self.tematica.id, semana_id=self.semana.id)
        for record in (self.tematica, self.semana):
            with self.subTest(model=record._name), self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
                record.unlink()

    # --- Semanas ---------------------------------------------------------------------

    def test_semana_name_and_end(self):
        self.assertEqual(self.semana.date_end, date(2055, 3, 21))
        self.assertEqual(self.semana.name, "Semana 11 · 2055 (15/03–21/03)")

    def test_semana_iso_year(self):
        week = self.env["pegote.semana"].create({"date_start": date(2054, 12, 28)})
        self.assertEqual(week.name, "Semana 53 · 2054 (28/12–03/01)")
        self.assertEqual(week.date_end, date(2055, 1, 3))

    def test_semana_starts_on_monday(self):
        with self.assertRaises(ValidationError):
            self.env["pegote.semana"].create({"date_start": date(2055, 3, 17)})

    def test_semana_unique(self):
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.env["pegote.semana"].create({"date_start": date(2055, 3, 15)})

    def test_tematica_unique(self):
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.env["pegote.tematica"].create({"name": "Temática P1.1"})

    # --- Permisos --------------------------------------------------------------------

    def test_agent_reads_but_does_not_manage_catalogs(self):
        self.assertEqual(self.tematica.with_user(self.agent).name, "Temática P1.1")
        self.assertTrue(self.semana.with_user(self.agent).name)
        with self.assertRaises(AccessError):
            self.env["pegote.tematica"].with_user(self.agent).create({"name": "Temática nueva P1.1"})
        with self.assertRaises(AccessError):
            self.env["pegote.semana"].with_user(self.agent).create({"date_start": date(2055, 3, 22)})

    def test_admin_manages_catalogs(self):
        tematica = self.env["pegote.tematica"].with_user(self.admin).create({"name": "Temática nueva P1.1"})
        semana = self.env["pegote.semana"].with_user(self.admin).create({"date_start": date(2055, 3, 22)})
        tematica.unlink()
        semana.unlink()
