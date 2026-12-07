from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..services import escalation
from ..services.prompt import (
    DEFAULT_SIGNATURE,
    KNOWLEDGE_KINDS,
    TONES,
    assemble,
    knowledge_snapshot,
    reject_customer_text,
)


class PegotePrompt(models.Model):
    """Borrador del asistente (P3.4). Lo que responde de verdad es la última versión publicada.

    Hay uno, el de ``prompt_pegote``. El precio y las semanas no se escriben aquí.
    """

    _name = "pegote.prompt"
    _description = "Prompt del asistente"

    name = fields.Char(string="Nombre", required=True, default="Asistente")
    tone = fields.Selection(TONES, string="Tono", required=True, default="close")
    signature = fields.Char(string="Firma", required=True, default=DEFAULT_SIGNATURE, translate=True)
    instructions = fields.Text(string="Cómo se presenta", required=True, translate=True)
    knowledge_ids = fields.One2many("pegote.conocimiento", "prompt_id", string="Conocimiento")
    version_ids = fields.One2many("pegote.prompt.version", "prompt_id", string="Versiones")
    published_version_id = fields.Many2one(
        "pegote.prompt.version",
        string="Versión publicada",
        ondelete="restrict",
        copy=False,
        index=True,
    )
    version_label = fields.Char(string="Versión", compute="_compute_version_label")
    # Escalado y pausa (P3.9). Se aplican al momento: no forman parte de la versión publicada.
    bot_active = fields.Boolean(string="Asistente activo", default=True)
    handoff_payment = fields.Boolean(string="Falla un pago", default=True)
    handoff_new_theme = fields.Boolean(string="Piden temática nueva", default=True)
    handoff_custom_size = fields.Boolean(string="Medida especial", default=True)
    handoff_complaint = fields.Boolean(string="Hay una queja", default=True)
    handoff_full_week = fields.Boolean(string="Semana llena", default=False)

    @api.depends(
        "published_version_id",
        "tone",
        "signature",
        "instructions",
        "knowledge_ids.name",
        "knowledge_ids.kind",
        "knowledge_ids.body",
        "knowledge_ids.sequence",
        "knowledge_ids.active",
    )
    def _compute_version_label(self):
        for prompt in self:
            number = prompt.published_version_id.number
            if not number:
                prompt.version_label = self.env._("Sin publicar")
            elif prompt._draft_differs():
                prompt.version_label = self.env._("Versión %(number)s · hay cambios sin publicar", number=number)
            else:
                prompt.version_label = self.env._("Versión %(number)s", number=number)

    @api.constrains("signature", "instructions")
    def _check_wording(self):
        for prompt in self:
            for text in (prompt.signature, prompt.instructions):
                # False lo rechaza la columna. Aquí solo el texto que es espacios.
                if text and not text.strip():
                    raise ValidationError(self.env._("La firma y la presentación no pueden estar vacías."))
            reject_customer_text(self.env, prompt.signature, prompt.instructions)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_current(self):
        current = self.env.ref("pegote_art.prompt_pegote", raise_if_not_found=False)
        if current and current in self:
            raise UserError(self.env._("El prompt del asistente no se puede borrar."))

    @api.model
    def _current(self):
        prompt = self.env.ref("pegote_art.prompt_pegote", raise_if_not_found=False)
        if not prompt:
            raise UserError(self.env._("Falta el prompt del asistente."))
        return prompt

    def _check_editor(self):
        if self.env.su or self.env.user.has_group("pegote_art.group_pegote_admin"):
            return
        raise UserError(self.env._("Solo un administrador puede cambiar el asistente."))

    def _draft_differs(self):
        self.ensure_one()
        version = self.published_version_id
        if not version:
            return True
        articles = self.with_context(active_test=False).knowledge_ids
        return (
            version.tone != self.tone
            or (version.signature or "") != (self.signature or "")
            or (version.instructions or "") != (self.instructions or "")
            or list(version.knowledge_snapshot or []) != knowledge_snapshot(articles)
        )

    def _publish(self):
        self.ensure_one()
        if not self.env.context.get("pegote_prompt_bootstrap"):
            self._check_editor()
        body = assemble(self)
        articles = self.with_context(active_test=False).knowledge_ids
        number = max(self.version_ids.mapped("number") or [0]) + 1
        version = self.env["pegote.prompt.version"].create(
            {
                "prompt_id": self.id,
                "number": number,
                "tone": self.tone,
                "signature": self.signature,
                "instructions": self.instructions,
                "knowledge_snapshot": knowledge_snapshot(articles),
                "body": body,
                "user_id": self.env.user.id,
            }
        )
        self.published_version_id = version
        return version

    @api.model
    def _ensure_published(self):
        """Publica la primera versión al instalar, y no toca las siguientes."""
        prompt = self._current()
        if prompt.published_version_id:
            return prompt.published_version_id
        return prompt.with_context(pegote_prompt_bootstrap=True)._publish()

    def _restore_knowledge(self, snapshot):
        self.ensure_one()
        existing = self.with_context(active_test=False).knowledge_ids
        used = self.env["pegote.conocimiento"]
        for index, row in enumerate(snapshot or [], start=1):
            match = next(
                (article for article in existing if article.kind == row["kind"] and article.name == row["name"]),
                None,
            )
            values = {
                "name": row["name"],
                "kind": row["kind"],
                "body": row["body"],
                "sequence": row.get("sequence") or index * 10,
                "active": True,
            }
            if match:
                match.write(values)
                used |= match
            else:
                used |= self.env["pegote.conocimiento"].create({**values, "prompt_id": self.id})
        (existing - used).write({"active": False})

    def set_tone(self, tone):
        self.ensure_one()
        self._check_editor()
        if tone not in dict(TONES):
            raise UserError(self.env._("Ese tono no existe."))
        self.tone = tone

    def set_bot_active(self, active):
        """Enciende o apaga el asistente para todas las conversaciones."""
        self.ensure_one()
        self._check_editor()
        self.bot_active = bool(active)

    def toggle_handoff(self, code):
        """Enciende o apaga un caso de «Te pasa la conversación cuando…»."""
        self.ensure_one()
        self._check_editor()
        fname = escalation.CASE_FIELDS.get(code)
        if not fname:
            raise UserError(self.env._("Ese caso no existe."))
        self[fname] = not self[fname]

    def action_set_tone(self):
        self.set_tone(self.env.context.get("pegote_tone"))
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def action_publish(self):
        self._publish()
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def action_open_form(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Conocimiento"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
        }

    def action_open_versions(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Versiones"),
            "res_model": "pegote.prompt.version",
            "view_mode": "list,form",
            "domain": [("prompt_id", "=", self.id)],
            "target": "current",
        }


class PegoteConocimiento(models.Model):
    """Un bloque de lo que el asistente puede contar: qué es un Pegote, una pregunta, los tamaños o el estilo."""

    _name = "pegote.conocimiento"
    _description = "Conocimiento del asistente"
    _order = "sequence, id"

    prompt_id = fields.Many2one("pegote.prompt", required=True, ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    name = fields.Char(string="Título", required=True, translate=True)
    kind = fields.Selection(KNOWLEDGE_KINDS, string="Tipo", required=True, default="faq")
    body = fields.Text(string="Texto", required=True, translate=True)
    active = fields.Boolean(default=True)

    @api.constrains("name", "body")
    def _check_body(self):
        for article in self:
            for text in (article.name, article.body):
                if text and not text.strip():
                    raise ValidationError(self.env._("El título y el texto del conocimiento no pueden estar vacíos."))
            reject_customer_text(self.env, article.name, article.body)


class PegotePromptVersion(models.Model):
    """Copia publicada del prompt. No se modifica: un cambio es otra versión."""

    _name = "pegote.prompt.version"
    _description = "Versión del prompt"
    _order = "number desc, id desc"
    _rec_name = "number"

    prompt_id = fields.Many2one("pegote.prompt", string="Asistente", required=True, ondelete="restrict", index=True)
    number = fields.Integer(string="Número", required=True)
    tone = fields.Selection(TONES, string="Tono", required=True)
    signature = fields.Char(string="Firma", required=True)
    instructions = fields.Text(string="Cómo se presenta", required=True)
    knowledge_snapshot = fields.Json(string="Conocimiento", required=True)
    body = fields.Text(string="Texto publicado", required=True)
    user_id = fields.Many2one("res.users", string="Publicada por", index=True)

    _prompt_number_unique = models.Constraint("UNIQUE(prompt_id, number)", "Ya existe esa versión.")
    _number_positive = models.Constraint("CHECK(number > 0)", "La versión empieza en 1.")

    @api.depends("number")
    def _compute_display_name(self):
        for version in self:
            version.display_name = self.env._("Versión %s", version.number)

    @api.ondelete(at_uninstall=False)
    def _unlink_except_published(self):
        raise UserError(self.env._("Una versión publicada no se borra."))

    def action_restore(self):
        """Copia esta versión al borrador. La publicada sigue igual hasta que se publique otra vez."""
        self.ensure_one()
        prompt = self.prompt_id
        prompt._check_editor()
        prompt.write({"tone": self.tone, "signature": self.signature, "instructions": self.instructions})
        prompt._restore_knowledge(self.knowledge_snapshot or [])
        return prompt.action_open_form()
