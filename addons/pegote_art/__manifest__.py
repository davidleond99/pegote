{
    "name": "Pegote Art",
    "summary": "Pedidos, monigotes, cotizador, capacidad y asistente de Pegote Art",
    "version": "19.0.1.0.0",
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
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
}
