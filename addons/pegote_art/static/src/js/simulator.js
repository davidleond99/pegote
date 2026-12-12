import { Component, onWillStart, reactive, useRef, useState } from "@odoo/owl";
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

async function saveIfDirty(record) {
    if (await record.isDirty()) {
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
