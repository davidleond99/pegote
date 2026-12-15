import { registry } from "@web/core/registry";

/**
 * Rol que se muestra al pie de la barra lateral del backoffice (pegote_brand).
 * Pegote no tiene roles propios: el equipo es cualquier usuario interno (solo «admin»).
 */
registry
    .category("pegote_brand.sidebar_roles")
    .add("pegote_art.team", { group: "base.group_user", label: "Administrador", sequence: 10 });
