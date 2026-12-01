import { registry } from "@web/core/registry";

/**
 * Menú de usuario del backend: fuera "Ayuda" (abre odoo.com/buy) y
 * "Mi cuenta de Odoo.com".
 */
const userMenuItems = registry.category("user_menuitems");
for (const key of ["support", "odoo_account"]) {
    if (userMenuItems.contains(key)) {
        userMenuItems.remove(key);
    }
}
