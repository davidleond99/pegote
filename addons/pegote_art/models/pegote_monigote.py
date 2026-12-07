import mimetypes
import re
import textwrap
from collections import defaultdict

from odoo import api, fields, models

# Caracteres que rompen un nombre de fichero al descargar el expediente.
_UNSAFE_FILENAME = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')

# Primer byte del base64: png, jpg y gif. wkhtmltopdf imprime esos; el resto se cita por nombre.
_PRINTABLE_PHOTO_MAGIC = frozenset({b"i", b"/", b"R"})

# Campos del monigote cuyo cambio queda en el historial del pedido (P1.6).
MONIGOTE_LOGGED_FIELDS = ("name", "hair_color", "hair_type", "clothing", "accessories", "notes")
_SUMMARY_FIELDS = {*MONIGOTE_LOGGED_FIELDS, "photo_ids", "sequence"}


class PegoteMonigote(models.Model):
    """Monigote (personaje) de un pedido, con sus datos de personalización y fotos.

    El precio base incluye uno; los extra los cuenta el cotizador (P1.9).
    """

    _name = "pegote.monigote"
    _description = "Monigote"
    _order = "order_id, sequence, id"

    order_id = fields.Many2one("sale.order", string="Pedido", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Nombre o referencia", help="Cómo lo llama el cliente: «Papá», «Lucía»…")
    hair_color = fields.Char(string="Color de pelo")
    hair_type = fields.Char(string="Tipo de pelo", help="Liso, rizado, corto, recogido, calvo…")
    clothing = fields.Text(string="Ropa")
    accessories = fields.Text(string="Accesorios")
    notes = fields.Text(string="Otros detalles")
    photo_ids = fields.Many2many(
        "ir.attachment",
        "pegote_monigote_photo_rel",
        "monigote_id",
        "attachment_id",
        string="Fotos de referencia",
        copy=False,  # al duplicar un pedido no se comparten fotos entre monigotes
    )
    photo_count = fields.Integer(string="Nº de fotos", compute="_compute_photo_count")
    photo_names = fields.Text(string="Nombres de las fotos", compute="_compute_photo_names")

    @api.depends("photo_ids")
    def _compute_photo_count(self):
        for monigote in self:
            monigote.photo_count = len(monigote.photo_ids)

    @api.depends("photo_ids.name")
    def _compute_photo_names(self):
        for monigote in self:
            monigote.photo_names = "\n".join(monigote.photo_ids.sorted("id").mapped("name"))

    @api.depends("name", "order_id.monigote_ids")
    def _compute_display_name(self):
        for monigote in self:
            # En el formulario, un monigote nuevo aún puede no estar en la lista del pedido.
            siblings = monigote.order_id.monigote_ids.ids
            position = siblings.index(monigote.id) + 1 if monigote.id in siblings else 0
            label = self.env._("Monigote %(position)s", position=position) if position else self.env._("Monigote")
            monigote.display_name = f"{label} · {monigote.name}" if monigote.name else label

    @api.model_create_multi
    def create(self, vals_list):
        monigotes = super().create(vals_list)
        monigotes._link_photos()
        monigotes.order_id.monigote_ids._name_photos()
        monigotes._log_on_orders(
            {monigote: monigote.display_name for monigote in monigotes}, self.env._("Monigote añadido")
        )
        if not self.env.context.get("pegote_monigote_nolog"):
            # Más fichas que monigotes presupuestados: el cotizador sube el número (P1.11).
            monigotes.order_id.filtered("pegote_size")._pegote_update_quote_lines()
        monigotes.order_id._pegote_forget_monigote_confirmation()
        return monigotes

    def write(self, vals):
        orders = self.order_id
        before = self._snapshot_for_log(vals)
        result = super().write(vals)
        if "photo_ids" in vals:
            self._link_photos()
        if {"photo_ids", "name", "sequence", "order_id"} & vals.keys():
            # El nombre lleva el puesto del monigote: un cambio reordena a los demás del pedido.
            (orders | self.order_id).monigote_ids._name_photos()
        self._log_changes(before)
        if _SUMMARY_FIELDS & set(vals):
            self.order_id._pegote_forget_monigote_confirmation()
        return result

    def unlink(self):
        orders = self.order_id
        lines_by_order = defaultdict(list)
        if self._log_enabled():
            for monigote in self:
                lines_by_order[monigote.order_id].append(monigote.display_name)
        result = super().unlink()
        orders.exists().monigote_ids._name_photos()
        orders = orders.exists()
        orders._log_monigote_lines({order: lines_by_order[order] for order in orders}, self.env._("Monigote quitado"))
        orders._pegote_forget_monigote_confirmation()
        return result

    # --- Historial en el pedido (P1.6) -------------------------------------------------

    def _log_enabled(self):
        context = self.env.context
        return not (
            context.get("tracking_disable") or context.get("mail_notrack") or context.get("pegote_monigote_nolog")
        )

    def _log_on_orders(self, lines_by_monigote, title):
        """Deja una nota por pedido con una línea por monigote."""
        if not self._log_enabled():
            return
        lines_by_order = defaultdict(list)
        for monigote, line in lines_by_monigote.items():
            lines_by_order[monigote.order_id].append(line)
        self.order_id._log_monigote_lines(lines_by_order, title)

    def _snapshot_for_log(self, vals):
        """Valores antes de escribir, solo de los campos que cambian y se registran."""
        fnames = [fname for fname in (*MONIGOTE_LOGGED_FIELDS, "photo_ids") if fname in vals]
        if not fnames or not self._log_enabled():
            return {}
        return {monigote: {fname: monigote._value_for_log(fname) for fname in fnames} for monigote in self}

    def _log_changes(self, before):
        lines = {}
        for monigote, old_values in before.items():
            changes = []
            for fname, old in old_values.items():
                new = monigote._value_for_log(fname)
                if old != new:
                    changes.append(f"{monigote._fields[fname]._description_string(self.env)}: {old} → {new}")
            if changes:
                lines[monigote] = f"{monigote.display_name} · {'; '.join(changes)}"
        self._log_on_orders(lines, self.env._("Monigote modificado"))

    def _value_for_log(self, fname):
        if fname == "photo_ids":
            return len(self.photo_ids)
        return textwrap.shorten(self[fname] or "", width=60, placeholder="…") or "—"

    def _link_photos(self):
        """Ata las fotos al monigote: heredan sus permisos y se borran con él."""
        for monigote in self:
            # Solo fotos sueltas (subidas sin registro o a otro modelo); las de otro
            # monigote no se reasignan.
            unlinked = monigote.photo_ids.filtered(
                lambda att, monigote=monigote: att.res_model != monigote._name or not att.res_id
            )
            if unlinked:
                unlinked.sudo().write({"res_model": monigote._name, "res_id": monigote.id})

    # --- Expediente (P2.7) -------------------------------------------------------------

    def _name_photos(self):
        """Nombre de cada foto: ID del pedido, monigote y posición, para agruparlas al descargar."""
        for monigote in self:
            names = monigote._photo_filenames()
            photos = monigote.photo_ids.sorted("id")
            if len(names) != len(photos):
                continue
            for photo, name in zip(photos, names, strict=True):
                if photo.name != name:
                    photo.sudo().write({"name": name})

    def _photo_filenames(self):
        """Nombres que debe llevar el expediente. Vacío si el pedido aún no tiene ID."""
        self.ensure_one()
        order_ref = _filename_part(self.order_id.name)
        if not order_ref or order_ref == self.env._("New"):
            return []
        label = _filename_part(self.display_name)
        return [
            f"{order_ref} · {label} · {index}{self._photo_extension(photo)}"
            for index, photo in enumerate(self.photo_ids.sorted("id"), start=1)
        ]

    def _production_sheet_photos(self):
        """Fotos que entran en la ficha de producción y las que solo se citan por su nombre."""
        self.ensure_one()
        photos = self.photo_ids.sorted("id")
        printable = photos.filtered(lambda photo: bool(photo.datas) and photo.datas[:1] in _PRINTABLE_PHOTO_MAGIC)
        return {"printable": printable, "other": photos - printable}

    def _production_sheet_hair(self):
        """«Castaño, corto»: color y tipo en una sola línea, para la ficha."""
        self.ensure_one()
        return ", ".join(part for part in (self.hair_color, self.hair_type) if part)

    def _photo_extension(self, photo):
        name = photo.name or ""
        if "." in name:
            ext = name.rsplit(".", 1)[1].lower()
            if ext.isalnum() and 1 <= len(ext) <= 8:
                return f".{ext}"
        guessed = mimetypes.guess_extension(photo.mimetype or "") or ""
        return ".jpg" if guessed == ".jpe" else guessed


def _filename_part(value):
    return re.sub(r" +", " ", _UNSAFE_FILENAME.sub(" ", value or "")).strip()
