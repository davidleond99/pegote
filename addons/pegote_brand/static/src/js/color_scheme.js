import { cookie } from "@web/core/browser/cookie";
import { registry } from "@web/core/registry";

/**
 * Siempre en claro (el sistema Taller no tiene modo oscuro). Sustituye el servicio de
 * web_enterprise, que fija la cookie «color_scheme» según el sistema operativo y recarga la
 * página para cargar los estilos oscuros. El servidor también devuelve siempre «light»
 * (models/ir_http.py). Misma API que el original.
 */
const LIGHT = "light";

export const pegoteColorSchemeService = {
    start() {
        if (cookie.get("color_scheme") !== LIGHT) {
            cookie.set("color_scheme", LIGHT);
        }
        return {
            systemColorScheme: LIGHT,
            currentColorScheme: LIGHT,
            userColorScheme: LIGHT,
        };
    },
};

registry.category("services").add("color_scheme", pegoteColorSchemeService, { force: true });
