"""Capacidad (P1.13–P1.18): semanas, reserva temporal, confirmación segura y lista de espera."""

from contextlib import closing
from datetime import date, timedelta

from psycopg2 import IntegrityError
from psycopg2.errors import LockNotAvailable

from odoo import SUPERUSER_ID, api, fields, sql_db
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.pegote_art.services import capacity

from .common import PegoteCase


@tagged("post_install", "-at_install", "pegote")
class TestCapacity(PegoteCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.week = cls._week(0, capacity=2)
        cls.next_week = cls._week(1, capacity=2)

    def _confirmed(self, week, count=1):
        orders = self.env["sale.order"]
        for _index in range(count):
            order = self._order(semana_id=week.id)
            order.action_confirm()
            orders |= order
        return orders

    # --- Semanas (P1.13) -----------------------------------------------------------------

    def test_week_load(self):
        self._confirmed(self.week)
        self._send_payment_link(self._order(semana_id=self.week.id))
        self._order(semana_id=self.week.id)  # consulta: no ocupa
        self.assertRecordValues(
            self.week,
            [
                {
                    "confirmed_count": 1,
                    "reserved_count": 1,
                    "free_count": 0,
                    "load_label": "2 de 2",
                    "availability": "full",
                }
            ],
        )

    def test_occupying_stages(self):
        order = self._confirmed(self.week)
        for stage in ("production", "shipped", "done"):
            order.pegote_stage = stage
            self.assertEqual(self.week.confirmed_count, 1, stage)

    def test_cancelled_orders_free_the_week(self):
        order = self._confirmed(self.week)
        order.pegote_stage = "cancelled"
        self.assertEqual(self.week.confirmed_count, 0)
        self.assertEqual(self.week.free_count, 2)

    def test_blocked_week(self):
        self.week.action_pegote_block()
        self.assertEqual(self.week.availability, "blocked")
        self.assertEqual(self.week.free_count, 0)
        self.assertEqual(self.week.load_label, "—")
        self.week.action_pegote_unblock()
        self.assertEqual(self.week.availability, "free")

    def test_short_name(self):
        self.assertEqual(self.week.short_name, "S2 · 6 – 12 ene")
        turn = self.env["pegote.semana"].create({"date_start": date(2030, 12, 30)})
        self.assertEqual(turn.short_name, "S1 · 30 dic – 5 ene")

    def test_new_weeks_take_company_capacity(self):
        self.env.company.pegote_week_capacity = 5
        week = self.env["pegote.semana"].create({"date_start": date(2032, 3, 1)})
        self.assertEqual(week.capacity, 5)

    def test_capacity_cannot_be_negative(self):
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.week.capacity = -1
            self.week.flush_recordset()

    def test_ensure_weeks(self):
        start = date(2033, 2, 16)  # miércoles
        capacity.ensure_weeks(self.env, start, count=4)
        weeks = self.env["pegote.semana"].search([("date_start", ">=", date(2033, 2, 14))])
        self.assertEqual(weeks.mapped("date_start")[:4], [date(2033, 2, 14) + timedelta(weeks=n) for n in range(4)])
        capacity.ensure_weeks(self.env, start, count=4)  # idempotente
        self.assertEqual(self.env["pegote.semana"].search_count([("date_start", ">=", date(2033, 2, 14))]), 4)

    def test_first_free_week_skips_full_and_blocked(self):
        self._confirmed(self.week, 2)
        self.next_week.action_pegote_block()
        third = self.env["pegote.semana"].search([("date_start", "=", self.FIRST_MONDAY + timedelta(weeks=2))])
        third = third or self._week(2)
        self.assertEqual(capacity.first_free_week(self.env, self.FIRST_MONDAY), third)

    # --- Reserva temporal (P1.14) --------------------------------------------------------

    def test_payment_link_reserves_week(self):
        order = self._send_payment_link(self._order(user=self.agent, semana_id=self.week.id))
        self.assertTrue(order.pegote_has_reservation)
        expected = fields.Datetime.now() + timedelta(hours=48)
        self.assertAlmostEqual(order.pegote_reserved_until, expected, delta=timedelta(minutes=5))
        self.assertEqual(self.week.reserved_count, 1)

    def test_payment_link_needs_week(self):
        order = self._order()
        order.pegote_stage = "quote"
        with self.assertRaisesRegex(UserError, "Elige la semana"):
            order.pegote_stage = "pending_payment"
        self.assertEqual(order.pegote_stage, "quote")

    def test_full_week_refuses_reservation(self):
        self._confirmed(self.week, 2)
        order = self._order(semana_id=self.week.id)
        order.pegote_stage = "quote"
        with self.assertRaisesRegex(UserError, "completa"):
            order.pegote_stage = "pending_payment"
        self.assertFalse(order.pegote_reserved_until)

    def test_blocked_week_refuses_reservation(self):
        self.week.action_pegote_block()
        order = self._order(semana_id=self.week.id)
        order.pegote_stage = "quote"
        with self.assertRaisesRegex(UserError, "bloqueada"):
            order.pegote_stage = "pending_payment"

    def test_batch_cannot_overbook(self):
        orders = (
            self._order(semana_id=self.week.id)
            | self._order(semana_id=self.week.id)
            | self._order(semana_id=self.week.id)
        )
        orders.write({"pegote_stage": "quote"})
        with self.assertRaises(UserError):
            orders.write({"pegote_stage": "pending_payment"})
        self.assertEqual(self.week.reserved_count, 0)

    def test_going_back_releases(self):
        order = self._send_payment_link(self._order(semana_id=self.week.id))
        order.pegote_stage = "quote"
        self.assertFalse(order.pegote_reserved_until)
        self.assertEqual(self.week.reserved_count, 0)

    def test_expired_reservation_does_not_count(self):
        order = self._send_payment_link(self._order(semana_id=self.week.id))
        self._expire(order)
        self.assertEqual(self.week.reserved_count, 0)
        self.assertFalse(order.pegote_has_reservation)

    def test_cron_releases_expired(self):
        expired = self._send_payment_link(self._order(semana_id=self.week.id))
        valid = self._send_payment_link(self._order(semana_id=self.week.id))
        self._expire(expired)
        self.env["sale.order"]._cron_pegote_release_reservations()
        self.assertRecordValues(
            expired, [{"pegote_stage": "quote", "pegote_reserved_until": False, "semana_id": self.week.id}]
        )
        self.assertIn("ha caducado", expired.message_ids[0].body)
        self.assertEqual(valid.pegote_stage, "pending_payment")
        self.assertTrue(valid.pegote_has_reservation)

    def test_reservation_hours_setting(self):
        self.env.company.pegote_reservation_hours = 2
        order = self._send_payment_link(self._order(semana_id=self.week.id))
        self.assertLess(order.pegote_reserved_until, fields.Datetime.now() + timedelta(hours=3))

    # --- Confirmación segura (P1.15) -----------------------------------------------------

    def test_payment_with_reservation_confirms(self):
        order = self._send_payment_link(self._order(semana_id=self.week.id))
        self._confirmed(self.week)  # otro pedido llena la semana (1 confirmado + 1 reservado)
        order.action_confirm()  # paga: su hueco era suyo
        self.assertEqual(order.pegote_stage, "confirmed")
        self.assertFalse(order.pegote_week_conflict)
        self.assertFalse(order.pegote_reserved_until)
        self.assertEqual(self.week.confirmed_count, 2)

    def test_late_payment_with_room(self):
        order = self._send_payment_link(self._order(semana_id=self.week.id))
        self._expire(order)
        self.env["sale.order"]._cron_pegote_release_reservations()
        order.action_confirm()
        self.assertEqual(order.pegote_stage, "confirmed")
        self.assertFalse(order.pegote_week_conflict)

    def test_week_full_after_payment_goes_to_a_person(self):
        order = self._send_payment_link(self._order(user=self.agent, semana_id=self.week.id))
        self._expire(order)
        self._confirmed(self.week, 2)
        order.action_confirm()  # pago tardío: ya no cabe
        self.assertEqual(order.state, "sale")
        self.assertEqual(order.pegote_stage, "confirmed")
        self.assertTrue(order.pegote_week_conflict)
        activity = self._activities(order, "pegote_art.mail_activity_type_week_conflict")
        self.assertEqual(len(activity), 1)
        self.assertEqual(activity.user_id, self.agent, "El aviso va al comercial del pedido")
        self.assertIn("ya no tenía hueco", order.message_ids[0].body)
        self.assertEqual(self.week.load_label, "3 de 2")

    def test_payment_in_blocked_week_goes_to_a_person(self):
        order = self._send_payment_link(self._order(semana_id=self.week.id))
        self.week.action_pegote_block()
        order.action_confirm()
        self.assertTrue(order.pegote_week_conflict)

    def test_moving_conflicted_order_to_free_week(self):
        order = self._send_payment_link(self._order(semana_id=self.week.id))
        self._expire(order)
        self._confirmed(self.week, 2)
        order.action_confirm()
        order.semana_id = self.next_week
        self.assertFalse(order.pegote_week_conflict)
        self.assertEqual(self.next_week.confirmed_count, 1)

    def test_moving_confirmed_order_to_full_week_is_refused(self):
        order = self._confirmed(self.week)
        self._confirmed(self.next_week, 2)
        with self.assertRaisesRegex(UserError, "no tiene hueco"):
            order.semana_id = self.next_week
        self.assertEqual(order.semana_id, self.week)

    def test_manual_confirmation_in_full_week_is_refused(self):
        self._confirmed(self.week, 2)
        order = self._order(semana_id=self.week.id)
        order.with_context(pegote_stage_sync=True).write({"pegote_stage": "pending_payment"})
        with self.assertRaisesRegex(UserError, "completa"):
            order.pegote_stage = "confirmed"
        self.assertEqual(order.state, "draft")

    def test_confirmation_locks_the_week(self):
        """Dos transacciones a la vez: mientras una cuenta huecos, la otra no puede tocar la semana."""
        dbname = self.env.cr.dbname
        # Conexiones propias (las del test comparten transacción): A bloquea y B intenta.
        with closing(sql_db.db_connect(dbname).cursor()) as cr_a, closing(sql_db.db_connect(dbname).cursor()) as cr_b:
            env_a = api.Environment(cr_a, SUPERUSER_ID, {})
            week = env_a["pegote.semana"].create({"date_start": date(2034, 6, 5), "capacity": 1})
            cr_a.commit()
            try:
                capacity.lock_weeks(env_a["pegote.semana"].browse(week.id))
                with self.assertRaises(LockNotAvailable), mute_logger("odoo.sql_db"):
                    cr_b.execute("SELECT id FROM pegote_semana WHERE id = %s FOR UPDATE NOWAIT", [week.id])
                cr_b.rollback()
                cr_a.rollback()  # A termina: B ya puede tomar la fila
                cr_b.execute("SELECT id FROM pegote_semana WHERE id = %s FOR UPDATE NOWAIT", [week.id])
                self.assertEqual(cr_b.fetchone()[0], week.id)
                cr_b.rollback()
            finally:
                cr_a.rollback()
                cr_a.execute("DELETE FROM pegote_semana WHERE id = %s", [week.id])
                cr_a.commit()

    def test_last_slot_goes_to_one_reservation(self):
        """Dos reservas para el último hueco, una detrás de otra: solo entra la primera."""
        self._confirmed(self.week)
        first = self._order(semana_id=self.week.id)
        second = self._order(semana_id=self.week.id)
        self._send_payment_link(first)
        second.pegote_stage = "quote"
        with self.assertRaises(UserError):
            second.pegote_stage = "pending_payment"
        self.assertTrue(first.pegote_has_reservation)

    # --- Lista de espera (P1.16) ---------------------------------------------------------

    def _full_week_with_waitlist(self, waiting=2):
        reserved = self._send_payment_link(self._order(semana_id=self.week.id))
        self._confirmed(self.week)
        entries = self.env["pegote.espera"]
        for _index in range(waiting):
            order = self._order(user=self.agent, semana_id=self.week.id)
            order.with_user(self.agent).action_pegote_join_waitlist()
            entries |= order.waitlist_ids
        return reserved, entries

    def test_join_waitlist_once(self):
        order = self._order(semana_id=self.week.id)
        order.action_pegote_join_waitlist()
        order.action_pegote_join_waitlist()
        self.assertEqual(len(order.waitlist_ids), 1)
        self.assertEqual(self.week.waiting_count, 1)
        with self.assertRaises(UserError):
            self._order().action_pegote_join_waitlist()

    def test_released_slot_notifies_first_in_line(self):
        reserved, entries = self._full_week_with_waitlist()
        self._expire(reserved)
        self.env["sale.order"]._cron_pegote_release_reservations()
        self.assertEqual(entries.mapped("state"), ["notified", "waiting"])
        first = entries[0].order_id
        self.assertEqual(len(self._activities(first, "pegote_art.mail_activity_type_waitlist_slot")), 1)
        self.assertIn("Hueco libre", first.message_ids[0].body)

    def test_cancellation_notifies(self):
        _reserved, entries = self._full_week_with_waitlist(1)
        self.week.order_ids.filtered(lambda order: order.pegote_stage == "confirmed").pegote_stage = "cancelled"
        self.assertEqual(entries.state, "notified")

    def test_more_capacity_notifies_as_many_as_slots(self):
        _reserved, entries = self._full_week_with_waitlist(3)
        self.week.with_user(self.admin).capacity = 4
        self.assertEqual(entries.mapped("state"), ["notified", "notified", "waiting"])

    def test_blocked_week_does_not_notify(self):
        reserved, entries = self._full_week_with_waitlist(1)
        self.week.action_pegote_block()
        self._expire(reserved)
        self.env["sale.order"]._cron_pegote_release_reservations()
        self.assertEqual(entries.state, "waiting")
        self.week.action_pegote_unblock()
        self.assertEqual(entries.state, "notified")

    def test_withdrawn_entries_are_skipped(self):
        reserved, entries = self._full_week_with_waitlist()
        entries[0].action_pegote_cancel()
        self._expire(reserved)
        self.env["sale.order"]._cron_pegote_release_reservations()
        self.assertEqual(entries.mapped("state"), ["cancelled", "notified"])

    # --- Vista de carga y permisos (P1.17) -----------------------------------------------

    def _flush_tracking(self):
        """Fuerza el seguimiento pendiente (se escribe al confirmar la transacción)."""
        self.env.flush_all()
        self.env.cr.flush()

    def test_capacity_change_is_tracked(self):
        self._flush_tracking()  # lo creado en la misma transacción no se sigue
        self.week.with_user(self.admin).capacity = 5
        self.week.with_user(self.admin).action_pegote_block()
        self._flush_tracking()
        tracked = self.week.message_ids.tracking_value_ids.field_id.mapped("name")
        self.assertIn("capacity", tracked)
        self.assertIn("blocked", tracked)

    def test_agent_reads_load_but_does_not_adjust(self):
        week = self.week.with_user(self.agent)
        self.assertEqual(week.free_count, 2)
        with self.assertRaises(AccessError):
            week.capacity = 9
        with self.assertRaises(AccessError):
            week.action_pegote_block()

    def test_taller_settings(self):
        settings = self.env["pegote.taller.settings"].with_user(self.admin).create({})
        self.assertEqual(settings.pegote_reservation_hours, 48)
        settings.write({"pegote_week_capacity": 7, "pegote_reservation_hours": 24})
        settings.action_save()
        self.assertEqual(self.env.company.pegote_week_capacity, 7)
        self.assertEqual(self.env.company.pegote_reservation_hours, 24)
        with self.assertRaises(AccessError):
            self.env["pegote.taller.settings"].with_user(self.agent).create({})

    def test_views_load(self):
        for view in ("list", "form", "search"):
            with self.subTest(view=view):
                self.env["pegote.semana"].with_user(self.agent).get_view(view_type=view)
        self.env["sale.order"].with_user(self.agent).get_view(
            self.env.ref("pegote_art.view_order_form_pegote").id, "form"
        )
