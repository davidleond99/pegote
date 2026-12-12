import { registry } from "@web/core/registry";

/**
 * Menú de usuario del backend: fuera "Ayuda" (abre odoo.com/buy) y
 * "Mi cuenta de Odoo.com". Fuera también el estado de presencia («En línea»), que
 * solo sirve para el chat interno de Odoo, quitado de la barra superior (systray.js).
 */
const userMenuItems = registry.category("user_menuitems");
for (const key of ["support", "odoo_account", "im_status"]) {
    if (userMenuItems.contains(key)) {
        userMenuItems.remove(key);
    }
}
