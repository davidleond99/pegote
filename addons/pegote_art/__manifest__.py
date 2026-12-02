{
    "name": "Pegote Art",
    "summary": "Pedidos, monigotes, cotizador, capacidad y asistente de Pegote Art",
    "version": "19.0.1.8.0",
    "category": "Sales",
    "author": "UAIOS",
    "license": "OEEL-1",
    "depends": [
        "sale_management",
        "crm",
        "account",
        "l10n_es",
        "mail",
    ],
    "data": [
        "security/pegote_security.xml",
        "security/ir.model.access.csv",
        "data/res_company_data.xml",
        "data/pegote_tematica_data.xml",
        "data/mail_activity_type_data.xml",
        "views/sale_order_views.xml",
        "views/pegote_tematica_views.xml",
        "views/pegote_menus.xml",
        "views/portal_templates.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "pegote_art/static/src/js/sidebar_roles.js",
        ],
    },
    "post_init_hook": "post_init_hook",
}
