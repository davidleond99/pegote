// Auditoría de contraste (WCAG 2.1 AA) de login, página del pedido y backoffice contra pegote_dev.
// Calcula, para cada texto visible, su contraste con el fondo real (mezclando capas
// semitransparentes) y lista lo que no llega a 4.5:1 (3:1 en texto grande).
//
// Uso: node scripts/audit_contrast.mjs [carpeta-salida]
// Variables: PEGOTE_URL (http://localhost:8069), PLAYWRIGHT_MODULE (ruta al paquete
// playwright si no está instalado en el proyecto), CHROME_PATH (Chromium de la caché).
// Usuarios de scripts/reset_dev.sh. El cliente no tiene cuenta: su pedido se abre con el enlace (token).
import { createRequire } from "node:module";
import fs from "node:fs";

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.PLAYWRIGHT_MODULE || "playwright");
const BASE = process.env.PEGOTE_URL || "http://localhost:8069";
const OUT = process.argv[2] || "tarea/contraste";
fs.mkdirSync(OUT, { recursive: true });

// Se ejecuta en la página: devuelve los textos con contraste insuficiente.
function audit() {
    const parse = (value) => {
        let m = value.match(/^rgba?\(([^)]+)\)/);
        if (m) {
            const p = m[1].split(/[\s,/]+/).filter(Boolean).map(Number);
            return { r: p[0], g: p[1], b: p[2], a: p.length > 3 ? p[3] : 1 };
        }
        m = value.match(/^color\(srgb ([^)]+)\)/);
        if (m) {
            const p = m[1].split(/[\s/]+/).filter(Boolean).map(Number);
            return { r: p[0] * 255, g: p[1] * 255, b: p[2] * 255, a: p.length > 3 ? p[3] : 1 };
        }
        return null;
    };
    const blend = (top, under) => ({
        r: top.r * top.a + under.r * (1 - top.a),
        g: top.g * top.a + under.g * (1 - top.a),
        b: top.b * top.a + under.b * (1 - top.a),
        a: 1,
    });
    const lum = ({ r, g, b }) => {
        const f = (v) => ((v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    };
    const background = (el) => {
        const layers = [];
        for (let e = el; e; e = e.parentElement) {
            const cs = getComputedStyle(e);
            if (cs.backgroundImage !== "none" && !cs.backgroundImage.includes("gradient")) {
                return null; // texto sobre imagen: no se puede calcular
            }
            const c = parse(cs.backgroundColor);
            if (c && c.a > 0) {
                layers.push(c);
                if (c.a >= 1) break;
            }
        }
        let bg = { r: 255, g: 255, b: 255, a: 1 };
        for (let i = layers.length - 1; i >= 0; i--) bg = blend(layers[i], bg);
        return bg;
    };
    const visible = (el) => {
        const rect = el.getBoundingClientRect();
        if (rect.width < 1 || rect.height < 1) return false;
        for (let e = el; e; e = e.parentElement) {
            const cs = getComputedStyle(e);
            if (cs.visibility === "hidden" || cs.display === "none" || Number(cs.opacity) < 0.1) return false;
        }
        return true;
    };
    const describe = (el) => {
        const part = (e) => e.tagName.toLowerCase() + [...e.classList].slice(0, 3).map((c) => `.${c}`).join("");
        return [el.parentElement, el].filter(Boolean).map(part).join(" > ");
    };
    const hex = ({ r, g, b }) => "#" + [r, g, b].map((v) => Math.round(v).toString(16).padStart(2, "0")).join("");

    const found = new Map();
    for (const el of document.querySelectorAll("body *")) {
        if (["SCRIPT", "STYLE", "NOSCRIPT", "OPTION", "svg"].includes(el.tagName)) continue;
        if (el.closest("[disabled], .disabled, .o_disabled")) continue;
        const ownText = [...el.childNodes]
            .filter((n) => n.nodeType === Node.TEXT_NODE)
            .map((n) => n.textContent.trim())
            .join(" ")
            .trim();
        const isField = ["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName) && el.value && el.type !== "hidden";
        if (!ownText && !isField) continue;
        if (!visible(el)) continue;
        const cs = getComputedStyle(el);
        const bg = background(el);
        const fgRaw = parse(cs.color);
        if (!bg || !fgRaw) continue;
        const fg = fgRaw.a < 1 ? blend(fgRaw, bg) : fgRaw;
        const [hi, lo] = [lum(fg), lum(bg)].sort((a, b) => b - a);
        const ratio = (hi + 0.05) / (lo + 0.05);
        const size = parseFloat(cs.fontSize);
        const large = size >= 24 || (size >= 18.66 && Number(cs.fontWeight) >= 700);
        const min = large ? 3 : 4.5;
        if (ratio >= min) continue;
        const key = `${describe(el)}|${hex(fg)}|${hex(bg)}`;
        if (!found.has(key)) {
            found.set(key, {
                elemento: describe(el),
                texto: (ownText || el.value).slice(0, 50),
                color: hex(fg),
                fondo: hex(bg),
                contraste: Math.round(ratio * 100) / 100,
                minimo: min,
                blanco: lum(fg) > 0.8,
            });
        }
    }
    return [...found.values()];
}

const results = [];
let shotIndex = 0;

async function check(page, name, prepare) {
    try {
        if (prepare) await prepare(page);
        await page.waitForTimeout(1200);
        const issues = await page.evaluate(audit);
        const file = `${String(++shotIndex).padStart(2, "0")}-${name}.png`;
        await page.screenshot({ path: `${OUT}/${file}`, fullPage: false });
        results.push({ pantalla: name, url: page.url().replace(BASE, ""), captura: file, incidencias: issues });
    } catch (error) {
        results.push({ pantalla: name, error: String(error).slice(0, 200) });
    }
}

async function session(browser, path, user, colorScheme = "light") {
    const context = await browser.newContext({ viewport: { width: 1280, height: 800 }, locale: "es-ES", colorScheme });
    const page = await context.newPage();
    if (user) {
        await page.goto(`${BASE}${path}`);
        await page.fill("input[name=login]", user);
        await page.fill("input[name=password]", user);
        await page.click("button[type=submit]");
        await page.waitForURL(/\/odoo/);
        await page.waitForTimeout(1500);
    }
    return page;
}

// El bus de Odoo mantiene una conexión abierta: no se espera a «networkidle», sino a que
// se pinte la vista (backend), la página del portal o el login.
const READY = ".o_view_controller, .o_setting_container, .o-mail-Discuss, #wrap, .pg-login";
const ready = (page) => page.waitForSelector(READY, { timeout: 20000 }).catch(() => {});
const go = (path) => async (page) => {
    await page.goto(BASE + path);
    await ready(page);
};
const click = (selector) => async (page) => {
    await page.click(selector);
};

const browser = await chromium.launch(process.env.CHROME_PATH ? { executablePath: process.env.CHROME_PATH } : {});

// Sin sesión: el acceso del equipo y su aviso.
const anon = await session(browser);
for (const [name, path] of [
    ["login-equipo", "/equipo"],
    ["login-equipo-aviso", "/equipo?pg_aviso=solo_equipo"],
    ["recuperar-contrasena", "/web/reset_password"],
]) {
    await check(anon, name, go(path));
}

// Cliente: sin cuenta, abre su pedido con el enlace con token (lo pide el gestor por RPC).
const linkSession = await session(browser, "/equipo", "gestor");
const orderUrl = await linkSession.evaluate(async () => {
    const call = async (method, args) => {
        const response = await fetch("/web/dataset/call_kw", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ jsonrpc: "2.0", params: { model: "sale.order", method, args, kwargs: {} } }),
        });
        return (await response.json()).result;
    };
    const ids = await call("search", [[["state", "in", ["sent", "sale"]]]]);
    return ids && ids.length ? call("get_portal_url", [ids.slice(0, 1)]) : null;
});
await linkSession.context().close();
if (orderUrl) await check(anon, "pedido-por-enlace", go(orderUrl));

// Equipo: gestor y agente.
for (const user of ["gestor", "agente"]) {
    const page = await session(browser, "/equipo", user);
    await check(page, `${user}-entrada`);
    await check(page, `${user}-menu-usuario`, click(".o_user_menu button, .o_user_menu .dropdown-toggle"));
    await page.keyboard.press("Escape");
    await check(page, `${user}-lista`, click(".o_switch_view.o_list"));
    await check(page, `${user}-filtros`, click(".o_searchview_dropdown_toggler"));
    await page.keyboard.press("Escape");
    await check(page, `${user}-ficha`, click(".o_data_row .o_data_cell"));
    await check(page, `${user}-ficha-monigotes`, async (p) => {
        const tab = p.locator(".o_notebook .nav-link", { hasText: "Monigotes" });
        if (await tab.count()) await tab.first().click();
    });
}
const gestor = await session(browser, "/equipo", "gestor");
await check(gestor, "gestor-tematicas", go("/odoo/action-pegote_art.action_pegote_tematica"));
await check(gestor, "gestor-dialogo-descartar", async (page) => {
    await go("/odoo/action-pegote_art.action_pegote_tematica/new")(page);
    await page.click(".o_form_button_cancel, .o_form_button_save").catch(() => {});
});

// Usuario técnico: apps de Odoo que siguen instaladas.
const admin = await session(browser, "/equipo", "admin");
for (const [name, path] of [
    ["admin-entrada", "/odoo"],
    ["admin-ajustes", "/odoo/settings"],
    ["admin-facturas", "/odoo/action-account.action_move_out_invoice_type"],
    ["admin-discuss", "/odoo/discuss"],
    ["admin-usuarios", "/odoo/action-base.action_res_users"],
    ["gestor-pedido-nuevo", "/odoo/pedidos/new"],
]) {
    await check(admin, name, go(path));
}
// Cuadrícula de apps: solo el usuario técnico en modo desarrollador tiene más de una app.
await check(admin, "admin-apps-debug", async (page) => {
    await go("/odoo/pedidos?debug=1")(page);
    await page.click(".pg-nav-apps");
    await page.waitForSelector(".o_home_menu", { timeout: 10000 });
});

// Navegador en modo oscuro: Pegote se ve siempre en claro (pegote_brand/models/ir_http.py).
const darkAnon = await session(browser, null, null, "dark");
await check(darkAnon, "oscuro-login-equipo", go("/equipo"));
const darkGestor = await session(browser, "/equipo", "gestor", "dark");
await check(darkGestor, "oscuro-gestor-entrada");
const darkAdmin = await session(browser, "/equipo", "admin", "dark");
await check(darkAdmin, "oscuro-admin-apps-debug", async (page) => {
    await go("/odoo/pedidos?debug=1")(page);
    await page.click(".pg-nav-apps");
    await page.waitForSelector(".o_home_menu", { timeout: 10000 });
});

await browser.close();

const total = results.reduce((n, r) => n + (r.incidencias?.length || 0), 0);
fs.writeFileSync(`${OUT}/contraste.json`, JSON.stringify(results, null, 2));
for (const r of results) {
    if (r.error) {
        console.log(`⚠️  ${r.pantalla}: ${r.error}`);
        continue;
    }
    const mark = r.incidencias.length ? "❌" : "✅";
    console.log(`${mark} ${r.pantalla} (${r.url}): ${r.incidencias.length}`);
    for (const i of r.incidencias.slice(0, 12)) {
        console.log(`     ${i.contraste}:1 (mín ${i.minimo}) ${i.color} sobre ${i.fondo}  ${i.elemento}  «${i.texto}»`);
    }
}
console.log(total ? `\n❌ ${total} textos con poco contraste (detalle en ${OUT}/contraste.json)` : "\n✅ Sin problemas de contraste");
process.exitCode = total ? 1 : 0;
