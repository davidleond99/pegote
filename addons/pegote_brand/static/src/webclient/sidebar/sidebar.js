import { Component, onMounted, onWillStart, onWillUnmount, useState } from "@odoo/owl";
import { browser } from "@web/core/browser/browser";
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
// Última entrada marcada en esta pestaña: sobrevive a recargar la página.
const LAST_MENU_KEY = "pegote_brand.sidebar_menu";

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

    /**
     * Entrada que corresponde a la vista abierta.
     *
     * - La acción de la entrada (Pedidos, Semanas…).
     * - ``pegote_menu`` en el contexto de la acción: lo ponen las pantallas que se abren con
     *   una acción de servidor y devuelven otra (Conversaciones, Asistente).
     * - Si no casa ninguna (una ficha abierta desde un botón, o al recargar una de esas
     *   pantallas), se queda la última marcada en esta pestaña.
     */
    get activeMenuXmlid() {
        const action = this.actionService.currentController?.action;
        const entries = this.sections.flatMap((section) => [section, ...section.childrenTree]);
        const match =
            entries.find((menu) => menu.actionID && action?.id === menu.actionID) ||
            entries.find((menu) => menu.xmlid && action?.context?.pegote_menu === menu.xmlid);
        if (match) {
            browser.sessionStorage.setItem(LAST_MENU_KEY, match.xmlid);
            return match.xmlid;
        }
        return browser.sessionStorage.getItem(LAST_MENU_KEY);
    }

    isActive(menu) {
        return Boolean(menu.actionID && menu.xmlid && menu.xmlid === this.activeMenuXmlid);
    }

    href(menu) {
        return `/odoo/${menu.actionPath || "action-" + menu.actionID}`;
    }

    onMenuClick(menu, ev) {
        if (ev.ctrlKey || ev.metaKey || ev.shiftKey) {
            return; // abrir en otra pestaña: comportamiento normal del enlace
        }
        ev.preventDefault();
        browser.sessionStorage.setItem(LAST_MENU_KEY, menu.xmlid);
        this.menuService.selectMenu(menu);
    }

    onAppsClick(ev) {
        ev.preventDefault();
        this.homeMenu.toggle(true);
    }
}

registry.category("main_components").add("pegote_brand.Sidebar", { Component: PegoteSidebar });
