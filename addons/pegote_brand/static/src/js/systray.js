import { registry } from "@web/core/registry";

/**
 * Barra superior del backoffice: solo Actividades y el menú de usuario (y depuración, que
 * Odoo pone solo en modo desarrollador). Fuera el chat interno de Odoo (el equipo usa
 * Conversaciones), el nombre de la empresa (hay una sola) y el anuncio de Studio.
 */
const systray = registry.category("systray");
for (const key of ["mail.messaging_menu", "SwitchCompanyMenu", "PromoteStudioSystrayItem"]) {
    if (systray.contains(key)) {
        systray.remove(key);
    }
}
