"""Cotizador de Pegote (P1.9): la única fuente del precio de un cuadro.

Lo usan el pedido (líneas automáticas, P1.11) y, más adelante, el asistente (H3).
Regla del proyecto: el código calcula, la IA conversa. Los importes salen de los
productos de Pegote (pieza + tamaño, P1.8) y, si se indica, de una tarifa; son
precios finales con IVA incluido, como la tabla que se envía a los clientes.
"""

from dataclasses import dataclass, field

from odoo.exceptions import UserError
from odoo.tools import float_round

# Tamaño con presupuesto manual: el lienzo y el marco los pone una persona (P1.10).
CUSTOM_SIZE = "custom"
# El precio base incluye un monigote; el resto se cobran como extra.
INCLUDED_MONIGOTES = 1


class PricingError(UserError):
    """Datos que no permiten calcular un precio (tamaño desconocido, monigotes inválidos…)."""


@dataclass(frozen=True)
class QuoteLine:
    kind: str  # canvas, extra_monigote o frame
    product: object  # product.product
    quantity: int
    price_unit: float | None  # None: lo pone una persona

    @property
    def subtotal(self):
        return None if self.price_unit is None else self.price_unit * self.quantity


@dataclass(frozen=True)
class Quote:
    size: str
    monigotes: int
    frame: bool
    currency: object  # res.currency
    lines: tuple = field(default_factory=tuple)

    @property
    def manual(self):
        """Medida especial: necesita a una persona aunque ya tenga precio."""
        return self.size == CUSTOM_SIZE

    @property
    def priced(self):
        """Todas las líneas tienen importe."""
        return all(line.price_unit is not None for line in self.lines)

    @property
    def total(self):
        if not self.priced:
            return None
        return self.currency.round(sum(line.subtotal for line in self.lines))

    def as_dict(self):
        """Forma serializable, para el asistente y para registrar el cálculo."""
        return {
            "size": self.size,
            "monigotes": self.monigotes,
            "frame": self.frame,
            "manual": self.manual,
            "currency": self.currency.name,
            "total": self.total,
            "lines": [
                {
                    "kind": line.kind,
                    "concept": line.product.display_name,
                    "quantity": line.quantity,
                    "price_unit": line.price_unit,
                    "subtotal": line.subtotal,
                }
                for line in self.lines
            ],
        }


def _check_inputs(env, size, monigotes, frame, custom_price, custom_frame_price):
    if size not in env["sale.order"]._fields["pegote_size"].get_values(env):
        raise PricingError(env._("Tamaño desconocido: %(size)s.", size=size))
    if isinstance(monigotes, bool) or not isinstance(monigotes, int):
        raise PricingError(env._("El número de monigotes tiene que ser un número entero."))
    if monigotes < INCLUDED_MONIGOTES:
        raise PricingError(env._("Un Pegote lleva al menos un monigote."))
    if not isinstance(frame, bool):
        raise PricingError(env._("Indica si el cuadro lleva marco (sí o no)."))
    for value in (custom_price, custom_frame_price):
        if value is None:
            continue
        if size != CUSTOM_SIZE:
            raise PricingError(env._("Solo la medida especial lleva precio a mano."))
        if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
            raise PricingError(env._("El precio a mano tiene que ser un importe positivo."))


def _product(env, kind, size=False):
    product = env["product.product"].search(
        [
            ("pegote_kind", "=", kind),
            ("pegote_size", "=", size),
            ("sale_ok", "=", True),
            ("company_id", "in", [env.company.id, False]),
        ],
        limit=1,
    )
    if not product:
        raise PricingError(
            env._("Falta en el catálogo el producto de Pegote «%(kind)s %(size)s».", kind=kind, size=size or "")
        )
    return product


def _price(product, quantity, pricelist, currency):
    if pricelist:
        price = pricelist._get_product_price(product, quantity, currency=currency)
    else:
        price = product.currency_id._convert(product.lst_price, currency, round=False)
    return float_round(price, precision_rounding=currency.rounding)


def compute_quote(
    env,
    size,
    monigotes=INCLUDED_MONIGOTES,
    frame=False,
    *,
    custom_price=None,
    custom_frame_price=None,
    pricelist=None,
):
    """Presupuesto de un Pegote: lienzo (con 1 monigote) + monigotes extra + marco.

    :param size: código de tamaño (``small``, ``medium``, ``large``, ``large_plus``, ``custom``)
    :param int monigotes: monigotes del cuadro, incluido el del precio base (≥ 1)
    :param bool frame: con marco
    :param custom_price: precio del lienzo en medida especial (``None``: pendiente)
    :param custom_frame_price: precio del marco en medida especial (``None``: pendiente)
    :param pricelist: tarifa del pedido; sin ella, precio de venta del producto
    :raises PricingError: si los datos no son válidos o falta un producto
    """
    _check_inputs(env, size, monigotes, frame, custom_price, custom_frame_price)
    env = env(context=dict(env.context, active_test=True))
    currency = (pricelist and pricelist.currency_id) or env.company.currency_id
    custom = size == CUSTOM_SIZE

    def line(kind, quantity, product_size=False, manual_price=None):
        product = _product(env, kind, product_size)
        price = manual_price if custom and kind != "extra_monigote" else _price(product, quantity, pricelist, currency)
        if price is not None:
            price = float_round(price, precision_rounding=currency.rounding)
        return QuoteLine(kind=kind, product=product, quantity=quantity, price_unit=price)

    lines = [line("canvas", 1, size, custom_price)]
    extra = monigotes - INCLUDED_MONIGOTES
    if extra:
        lines.append(line("extra_monigote", extra))
    if frame:
        lines.append(line("frame", 1, size, custom_frame_price))
    return Quote(size=size, monigotes=monigotes, frame=frame, currency=currency, lines=tuple(lines))
