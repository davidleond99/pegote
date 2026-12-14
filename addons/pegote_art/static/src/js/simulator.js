import { Component, onMounted, onWillStart, onWillUnmount, reactive, useRef, useState } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { useService } from "@web/core/utils/hooks";
import { standardWidgetProps } from "@web/views/widgets/standard_widget_props";

/**
 * Simulador del asistente (maqueta 3c · Pruébalo).
 *
 * Cada mensaje va en dos llamadas: primero se guarda y se pinta, y luego, con el
 * asistente «escribiendo», se pide la respuesta. Los chips de escenario envían
 * sus frases igual, de una en una, sin volver a abrir la pantalla.
 */
const MODEL = "pegote.conversacion";

// Lo comparten los chips (arriba) y el compositor (abajo), que es quien lo pinta.
const sim = reactive({ busy: false, pendingText: "", typing: false });

async function sendLines(orm, record, lines) {
    sim.busy = true;
    try {
        for (const line of lines) {
            sim.pendingText = line;
            await orm.call(MODEL, "send_simulator_text", [[record.resId], line]);
            await record.load();
            sim.pendingText = "";
            sim.typing = !record.data.handed_off && record.data.bot_active !== false;
            await orm.call(MODEL, "answer_simulator", [[record.resId]]);
            await record.load();
            sim.typing = false;
        }
    } finally {
        Object.assign(sim, { busy: false, pendingText: "", typing: false });
    }
}

const GAP = 16;

/**
 * «Pruébalo» fijo con el hilo con scroll (Alberto, 2026-12-13).
 *
 * - Ajusta el panel a lo que se ve del formulario, debajo de su barra de botones (fija).
 * - Baja el hilo al último mensaje cada vez que cambia. El hilo es el kanban de mensajes,
 *   hermano del compositor, y se vuelve a pintar entero al cambiar de prueba: se observa
 *   el panel y se busca el hilo en cada cambio.
 */
function followThread(root) {
    const panel = root?.closest(".pg-sim");
    if (!panel) {
        return null;
    }
    const scroller = panel.closest(".o_form_sheet_bg");
    const fit = () => {
        if (!scroller) {
            return;
        }
        const bar = scroller.querySelector(".o_form_statusbar");
        const top = (bar?.offsetHeight || 0) + GAP;
        // Antes de bajar la página el panel empieza más abajo (debajo del título): se acorta
        // para que el compositor se vea siempre, y crece hasta quedarse fijo.
        const offset = panel.getBoundingClientRect().top - scroller.getBoundingClientRect().top;
        panel.style.setProperty("--pg-sim-top", `${top}px`);
        panel.style.setProperty("--pg-sim-height", `${scroller.clientHeight - Math.max(top, offset) - GAP}px`);
    };
    let height = -1;
    const toEnd = () => {
        const thread = panel.querySelector(".o_pegote_sim_thread");
        if (thread && thread.scrollHeight !== height) {
            height = thread.scrollHeight;
            thread.scrollTop = height;
        }
    };
    const mutations = new MutationObserver(toEnd);
    mutations.observe(panel, { childList: true, subtree: true });
    const resize = new ResizeObserver(() => {
        fit();
        toEnd();
    });
    if (scroller) {
        resize.observe(scroller);
        scroller.addEventListener("scroll", fit, { passive: true });
    }
    fit();
    toEnd();
    return () => {
        mutations.disconnect();
        resize.disconnect();
        scroller?.removeEventListener("scroll", fit);
    };
}

// Una prueba nueva aún no existe en la base: sin guardarla, el mensaje no tendría conversación.
async function saveIfDirty(record) {
    if (record.isNew || (await record.isDirty())) {
        await record.save();
    }
}

export class SimulatorComposer extends Component {
    static template = "pegote_art.SimulatorComposer";
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.sim = useState(sim);
        this.state = useState({ text: "" });
        this.input = useRef("input");
        this.root = useRef("root");
        let stop = null;
        onMounted(() => {
            stop = followThread(this.root.el);
        });
        onWillUnmount(() => stop?.());
    }

    async send() {
        const text = this.state.text.trim();
        if (!text || this.sim.busy) {
            return;
        }
        // Antes de esperar a nada. También en el campo: si se pulsa Enter antes de que OWL
        // pinte lo escrito, t-model no ve el cambio.
        this.state.text = "";
        this.input.el.value = "";
        await saveIfDirty(this.props.record);
        await sendLines(this.orm, this.props.record, [text]);
    }

    onKeydown(ev) {
        if (ev.key === "Enter" && !ev.shiftKey && !ev.isComposing) {
            ev.preventDefault();
            this.send();
        }
    }
}

export class SimulatorScenarios extends Component {
    static template = "pegote_art.SimulatorScenarios";
    static props = { ...standardWidgetProps };

    setup() {
        this.orm = useService("orm");
        this.sim = useState(sim);
        onWillStart(async () => {
            this.scenarios = await this.orm.searchRead("pegote.escenario", [], ["name"], { limit: 100 });
        });
    }

    isLoaded(scenario) {
        return this.props.record.data.scenario_id?.id === scenario.id;
    }

    async play(scenario) {
        if (this.sim.busy) {
            return;
        }
        const record = this.props.record;
        await saveIfDirty(record);
        const { conversation_id, lines } = await this.orm.call("pegote.escenario", "start_play", [
            [scenario.id],
            record.resId,
        ]);
        if (conversation_id === record.resId) {
            await record.load();
        } else {
            // La prueba abierta ya tenía mensajes: se cambia de registro sin reabrir la pantalla.
            await record.model.load({ resId: conversation_id, resIds: [conversation_id] });
        }
        await sendLines(this.orm, record.model.root, lines);
    }
}

registry.category("view_widgets").add("pegote_sim_composer", { component: SimulatorComposer });
registry.category("view_widgets").add("pegote_sim_scenarios", { component: SimulatorScenarios });
