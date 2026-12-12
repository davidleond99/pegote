from odoo.tools.sql import column_exists, drop_not_null

OLD_COLUMNS = (
    ("pegote_prompt", "tone"),
    ("pegote_prompt_version", "tone"),
    ("pegote_conocimiento", "kind"),
)


def migrate(cr, version):
    """El tono y el tipo de conocimiento dejan de ser campos (Alberto, 2026-12-12).

    Odoo no borra sus columnas: se les quita el NOT NULL antes de cargar el módulo para
    que las altas nuevas no fallen. Las columnas se leen y se borran en post-migrate.
    """
    for table, column in OLD_COLUMNS:
        if column_exists(cr, table, column):
            drop_not_null(cr, table, column)
