# Módulos permitidos en las bases de datos de Pegote. Se ejecuta dentro de `odoo shell`
# (ver scripts/modules.sh); `env` lo pone el shell.
#
# Permitidos = los módulos de Pegote + todas sus dependencias + EXTRAS. Todo lo demás que
# esté instalado sobra: suele entrar solo por `auto_install` al instalar una dependencia
# (OdooBot, IA, SMS, hojas de cálculo, contabilidad completa…) y Pegote no lo usa.
#
# PEGOTE_MODULES_MODE=check  → lista lo que sobra (línea PEGOTE_EXTRA_MODULES: …)
# PEGOTE_MODULES_MODE=prune  → además lo desinstala
# La salida (print) es lo que lee scripts/modules.sh: no es código de un módulo.
# pylint: disable=print-used
import os

ROOTS = ("pegote_art", "pegote_brand")

# Módulos que no son dependencia de Pegote pero se quieren instalados, con el motivo.
# Añadir aquí solo con la decisión anotada en el ROADMAP (Decisiones y bloqueos).
EXTRAS = {
    "rpc": "API XML-RPC/JSON-RPC: la usa el MCP de Odoo en desarrollo",
}

mode = os.environ.get("PEGOTE_MODULES_MODE", "check")
Module = env["ir.module.module"]  # noqa: F821  (lo define odoo shell)

allowed, pending = set(), [*ROOTS, *EXTRAS]
while pending:
    name = pending.pop()
    if name in allowed:
        continue
    allowed.add(name)
    pending += Module.search([("name", "=", name)]).dependencies_id.mapped("name")

installed = Module.search([("state", "in", ("installed", "to upgrade"))])
extra = sorted(set(installed.mapped("name")) - allowed)
print(f"PEGOTE_ALLOWED_COUNT: {len(allowed)}")
print(f"PEGOTE_INSTALLED_COUNT: {len(installed)}")
print(f"PEGOTE_EXTRA_MODULES: {' '.join(extra)}")

if mode == "prune" and extra:
    # Como los permitidos incluyen todas sus dependencias, ningún permitido depende de
    # un sobrante: desinstalarlos no arrastra nada de Pegote.
    Module.search([("name", "in", extra)]).button_immediate_uninstall()
    print(f"PEGOTE_UNINSTALLED: {' '.join(extra)}")
