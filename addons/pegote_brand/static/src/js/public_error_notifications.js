import { _t } from "@web/core/l10n/translation";
import { registry } from "@web/core/registry";

/**
 * Aviso de sesión caducada del portal ("Odoo Session Expired") sin la marca Odoo.
 * El mismo objeto se registra para SessionExpiredException y Forbidden.
 */
const notifications = registry.category("error_notifications");
for (const key of ["odoo.http.SessionExpiredException", "werkzeug.exceptions.Forbidden"]) {
    if (notifications.contains(key)) {
        Object.assign(notifications.get(key), {
            title: _t("Session Expired"),
            message: _t("Your session expired. The current page is about to be refreshed."),
        });
    }
}
