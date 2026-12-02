import { registry } from "@web/core/registry";

/**
 * Rol que se muestra al pie de la barra lateral del backoffice (pegote_brand).
 * El primero que tenga el usuario, por secuencia.
 */
const roles = registry.category("pegote_brand.sidebar_roles");
roles.add("pegote_art.admin", { group: "pegote_art.group_pegote_admin", label: "Administrador", sequence: 10 });
roles.add("pegote_art.agent", { group: "pegote_art.group_pegote_agent", label: "Agente", sequence: 20 });
