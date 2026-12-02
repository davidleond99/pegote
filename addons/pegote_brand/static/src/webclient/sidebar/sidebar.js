import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { user } from "@web/core/user";
import { useBus, useService } from "@web/core/utils/hooks";

/**
 * Roles que se muestran al pie de la barra lateral ("Marta · Administradora").
 * Cada módulo de negocio añade los suyos: { group: "módulo.xmlid", label: "Texto", sequence }.
 * Se muestra el primero (por secuencia) que tenga el usuario.
 */
export const sidebarRoles = registry.category("pegote_brand.sidebar_roles");

/**
 * Barra lateral del backoffice (maqueta «Pegote Sistema Taller», 3c): sello y «pegote»,
 * menús de la app actual (los de Odoo, con sus permisos) y el usuario al pie.
 *
 * Se monta como componente principal del cliente web y se fija a la izquierda por CSS
 * (backend.scss): así no se altera el DOM de Odoo, que da por hecho que la barra superior
 * y el gestor de acciones son hijos directos de <body>.
 */
export class PegoteSidebar extends Component {
    static template = "pegote_brand.Sidebar";
    static props = {};

    setup() {
        this.menuService = useService("menu");
        this.actionService = useService("action");
        this.homeMenu = useState(useService("home_menu"));
        this.state = useState({ role: "" });
        this.userName = user.name;
        useBus(this.env.bus, "MENUS:APP-CHANGED", () => this.render());
        useBus(this.env.bus, "ACTION_MANAGER:UI-UPDATED", () => this.render());
        onWillStart(async () => {
            this.state.role = await this.loadRole();
        });
        onMounted(() => document.body.classList.add("pg-with-sidebar"));
        onWillUnmount(() => document.body.classList.remove("pg-with-sidebar"));
    }

    async loadRole() {
        const roles = sidebarRoles.getAll().sort((a, b) => (a.sequence ?? 10) - (b.sequence ?? 10));
        for (const role of roles) {
            if (await user.hasGroup(role.group)) {
                return role.label;
            }
        }
        return "";
    }

    get apps() {
        return this.menuService.getApps();
    }

    get currentApp() {
        return this.homeMenu.hasHomeMenu ? null : this.menuService.getCurrentApp();
    }

    /** Entradas de la app actual: secciones con acción y grupos con sus hijas. */
    get sections() {
        const app = this.currentApp;
        if (!app) {
            return [];
        }
        return this.menuService.getMenuAsTree(app.id).childrenTree;
    }

    get showAppsEntry() {
        return this.apps.length > 1;
    }

    /** Activa si la vista que se está viendo pertenece a la acción de la entrada. */
    isActive(menu) {
        const controller = this.actionService.currentController;
        const actionId = controller?.action?.id;
        return Boolean(menu.actionID && actionId === menu.actionID);
    }

    href(menu) {
        return `/odoo/${menu.actionPath || "action-" + menu.actionID}`;
    }

    onMenuClick(menu, ev) {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey) {
            return; // abrir en otra pestaña: comportamiento normal del enlace
        }
        ev.preventDefault();
        this.menuService.selectMenu(menu);
    }

    /** El sello lleva al menú de aplicaciones si hay más de una; si no, recarga el inicio. */
    onBrandClick(ev) {
        if (this.showAppsEntry) {
            this.onAppsClick(ev);
        }
    }

    onAppsClick(ev) {
        ev.preventDefault();
        this.homeMenu.toggle(true);
    }
}

registry.category("main_components").add("pegote_brand.Sidebar", { Component: PegoteSidebar });
