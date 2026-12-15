from datetime import date, timedelta

from odoo import fields
from odoo.tests import TransactionCase, new_test_user

# Tabla de precios de julio 2026 (docs/requisitos.md), IVA incluido.
BASE_PRICES = {"small": 190.0, "medium": 230.0, "large": 290.0, "large_plus": 380.0}
EXTRA_MONIGOTE_PRICE = 35.0
FRAME_PRICES = {"small": 30.0, "medium": 35.0, "large": 40.0, "large_plus": 45.0}


# Usuario del equipo: Pegote no tiene roles propios (solo existe «admin», Odoo Enterprise cobra
# por usuario interno). Son los grupos de Odoo que lleva admin (security/pegote_security.xml).
TEAM_GROUPS = (
    "base.group_user,sales_team.group_sale_manager,product.group_product_manager,"
    "account.group_account_invoice,base.group_partner_manager"
)


def table_price(size, monigotes, frame):
    """Precio esperado según la tabla del cliente."""
    return BASE_PRICES[size] + EXTRA_MONIGOTE_PRICE * (monigotes - 1) + (FRAME_PRICES[size] if frame else 0.0)


class PegoteCase(TransactionCase):
    """Usuarios, cliente y semanas de prueba para el cotizador y la capacidad."""

    # Semanas lejanas: no chocan con las que crea el cron.
    FIRST_MONDAY = date(2031, 1, 6)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.agent = new_test_user(cls.env, login="pegote_agente_cap", groups=TEAM_GROUPS)
        cls.admin = new_test_user(cls.env, login="pegote_admin_cap", groups=TEAM_GROUPS)
        cls.customer = cls.env["res.partner"].create({"name": "Cliente cotizador"})
        cls.env.company.pegote_responsible_id = cls.admin
        cls.env.company.pegote_reservation_hours = 48

    @classmethod
    def _week(cls, offset=0, capacity=2, **values):
        return cls.env["pegote.semana"].create(
            {"date_start": cls.FIRST_MONDAY + timedelta(weeks=offset), "capacity": capacity, **values}
        )

    def _order(self, user=None, **values):
        model = self.env["sale.order"].with_user(user) if user else self.env["sale.order"]
        return model.create({"partner_id": self.customer.id, "pegote_size": "medium", **values})

    def _send_payment_link(self, order):
        """Lo que hará el enlace de pago (H2): pasar a «Pendiente de pago» reserva la semana."""
        order.pegote_stage = "quote"
        order.pegote_stage = "pending_payment"
        return order

    def _expire(self, orders):
        orders.with_context(pegote_stage_sync=True).write(
            {"pegote_reserved_until": fields.Datetime.now() - timedelta(minutes=1)}
        )

    def _activities(self, order, xmlid):
        activity_type = self.env.ref(xmlid)
        return order.activity_ids.filtered(lambda activity: activity.activity_type_id == activity_type)
