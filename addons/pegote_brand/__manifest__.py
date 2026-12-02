{
    "name": "Pegote Brand",
    "summary": "Marca blanca de Pegote Art: portal, correos, PDF y backend",
    "version": "19.0.1.4.0",
    "category": "Hidden",
    "author": "UAIOS",
    "license": "OEEL-1",
    "depends": [
        "web",
        "web_enterprise",
        "portal",
        "mail",
        "auth_signup",
        "auth_totp_portal",
        "sale",
        "account",
    ],
    "data": [
        "security/ir.model.access.csv",
        "views/web_templates.xml",
        "views/portal_templates.xml",
        "views/report_templates.xml",
        "data/res_company_data.xml",
        "data/ir_config_parameter_data.xml",
        "views/mail_templates.xml",
        "views/auth_totp_portal_templates.xml",
    ],
    "assets": {
        "web._assets_primary_variables": [
            (
                "before",
                "web_enterprise/static/src/scss/primary_variables.scss",
                "pegote_brand/static/src/scss/primary_variables.scss",
            ),
        ],
        "web.assets_backend": [
            "pegote_brand/static/src/scss/tokens.scss",
            "pegote_brand/static/src/scss/backend.scss",
            "pegote_brand/static/src/js/brand.js",
            "pegote_brand/static/src/js/error_dialogs.js",
            "pegote_brand/static/src/js/title_service.js",
            "pegote_brand/static/src/js/user_menu.js",
            "pegote_brand/static/src/xml/error_dialogs.xml",
            "pegote_brand/static/src/xml/notification_alert.xml",
        ],
        "web.assets_frontend": [
            "pegote_brand/static/src/scss/tokens.scss",
            "pegote_brand/static/src/scss/frontend.scss",
            "pegote_brand/static/src/js/brand.js",
            "pegote_brand/static/src/js/error_dialogs.js",
            "pegote_brand/static/src/js/public_error_notifications.js",
            "pegote_brand/static/src/xml/error_dialogs.xml",
        ],
        # Historial de mensajes del portal (shadow DOM): estilos y textos propios.
        "portal.assets_chatter_style": [
            "pegote_brand/static/src/scss/tokens.scss",
            "pegote_brand/static/src/scss/chatter.scss",
        ],
        "portal.assets_chatter": [
            "pegote_brand/static/src/xml/thread_empty.xml",
        ],
        "web.report_assets_common": [
            "pegote_brand/static/src/scss/tokens.scss",
            "pegote_brand/static/src/scss/report.scss",
        ],
    },
}
