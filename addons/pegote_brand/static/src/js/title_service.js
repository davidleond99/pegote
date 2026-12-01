import { registry } from "@web/core/registry";
import { titleService } from "@web/core/browser/title_service";

import { BRAND_NAME } from "./brand";

/**
 * El servicio estándar pone "Odoo" en la pestaña cuando no hay ninguna parte
 * de título (p. ej. en el menú de inicio). Se sustituye por la marca.
 */
export const pegoteTitleService = {
    ...titleService,
    start() {
        const service = titleService.start(...arguments);
        const { setCounters, setParts } = service;
        const brand = () => {
            if (!Object.keys(service.getParts()).length) {
                document.title = document.title.replace(/Odoo$/, BRAND_NAME);
            }
        };
        service.setCounters = (counters) => {
            setCounters(counters);
            brand();
        };
        service.setParts = (parts) => {
            setParts(parts);
            brand();
        };
        brand();
        return service;
    },
};

registry.category("services").add("title", pegoteTitleService, { force: true });
