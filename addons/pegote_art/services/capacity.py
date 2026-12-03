"""Capacidad del taller (P1.13–P1.16): cuántos cuadros caben en cada semana.

Una semana tiene una capacidad en cuadros. La ocupan los pedidos confirmados (pagados
o confirmados a mano, también en producción, enviados o cerrados) y los que tienen una
reserva sin pagar vigente. Las comprobaciones que deciden si cabe un pedido más se
hacen con la fila de la semana bloqueada (``FOR UPDATE``) para que dos pagos o dos
reservas a la vez no se cuelen en el último hueco.
"""

from datetime import timedelta

from odoo import fields

# Etapas que ocupan la semana de forma definitiva.
OCCUPYING_STAGES = ("confirmed", "production", "shipped", "done")
# Etapas en las que una reserva sin pagar ocupa hueco mientras no caduque.
RESERVABLE_STAGES = ("inquiry", "quote", "pending_payment")


def lock_weeks(weeks):
    """Bloquea las filas de las semanas hasta el final de la transacción (orden fijo: sin interbloqueos)."""
    if weeks:
        weeks.env.cr.execute(
            "SELECT id FROM pegote_semana WHERE id IN %s ORDER BY id FOR UPDATE",
            [tuple(sorted(weeks.ids))],
        )


def _order_domain(week, exclude_orders=None):
    domain = [("semana_id", "=", week.id)]
    if exclude_orders:
        domain.append(("id", "not in", exclude_orders.ids))
    return domain


def confirmed_count(week, exclude_orders=None):
    orders = week.env["sale.order"].sudo()
    return orders.search_count([*_order_domain(week, exclude_orders), ("pegote_stage", "in", OCCUPYING_STAGES)])


def reserved_count(week, exclude_orders=None, now=None):
    orders = week.env["sale.order"].sudo()
    return orders.search_count(
        [
            *_order_domain(week, exclude_orders),
            ("pegote_stage", "in", RESERVABLE_STAGES),
            ("pegote_reserved_until", ">", now or fields.Datetime.now()),
        ]
    )


def free_count(week, exclude_orders=None, now=None):
    """Huecos libres (nunca negativo). Una semana bloqueada no tiene huecos."""
    if week.blocked:
        return 0
    taken = confirmed_count(week, exclude_orders) + reserved_count(week, exclude_orders, now)
    return max(week.capacity - taken, 0)


def has_room(week, exclude_orders=None, now=None):
    """¿Cabe un cuadro más? ``exclude_orders``: pedidos que se están colocando (no se cuentan)."""
    return free_count(week, exclude_orders, now) > 0


def ensure_weeks(env, start=None, count=26):
    """Crea las semanas que falten desde la semana de ``start`` (hoy por defecto)."""
    today = start or fields.Date.context_today(env["pegote.semana"])
    monday = today - timedelta(days=today.weekday())
    wanted = [monday + timedelta(weeks=offset) for offset in range(count)]
    weeks = env["pegote.semana"].sudo()
    existing = set(weeks.with_context(active_test=False).search([("date_start", "in", wanted)]).mapped("date_start"))
    missing = [day for day in wanted if day not in existing]
    if missing:
        weeks.create([{"date_start": day} for day in missing])


def available_weeks(env, start=None, limit=4):
    """Próximas semanas con hueco, de la más cercana a la más lejana."""
    ensure_weeks(env, start)
    today = start or fields.Date.context_today(env["pegote.semana"])
    monday = today - timedelta(days=today.weekday())
    candidates = env["pegote.semana"].search([("date_start", ">=", monday), ("blocked", "=", False)])
    return candidates.filtered(has_room)[:limit]


def first_free_week(env, start=None):
    """Primera semana con hueco (la que se ofrece al cliente)."""
    return available_weeks(env, start, limit=1)
