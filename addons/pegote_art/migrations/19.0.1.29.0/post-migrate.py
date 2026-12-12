from odoo import SUPERUSER_ID, api
from odoo.tools import SQL
from odoo.tools.sql import column_exists

NEUTRAL_TONE = "Tutea. Frases cortas y un tono más sobrio. Sin jerga ni tecnicismos."
OLD_COLUMNS = (
    ("pegote_prompt", "tone"),
    ("pegote_prompt_version", "tone"),
    ("pegote_conocimiento", "kind"),
)


def migrate(cr, version):
    """Tono y casos de escalado como texto libre del conocimiento (Alberto, 2026-12-12).

    Si el administrador había elegido el tono «Neutro», el artículo «Tono y estilo» lo
    conserva. Después se borran las columnas viejas y se publica una versión con las
    reglas nuevas (escalado por lo que diga el conocimiento).
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    prompt = env.ref("pegote_art.prompt_pegote", raise_if_not_found=False)
    article = env.ref("pegote_art.conocimiento_tono", raise_if_not_found=False)
    if prompt and article and column_exists(cr, "pegote_prompt", "tone"):
        cr.execute(SQL("SELECT tone FROM pegote_prompt WHERE id = %s", prompt.id))
        row = cr.fetchone()
        if row and row[0] == "neutral":
            article.body = NEUTRAL_TONE
    for table, column in OLD_COLUMNS:
        if column_exists(cr, table, column):
            cr.execute(SQL("ALTER TABLE %s DROP COLUMN %s", SQL.identifier(table), SQL.identifier(column)))
    if prompt:
        prompt.with_context(pegote_prompt_bootstrap=True)._publish()
