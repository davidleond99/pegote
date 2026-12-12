/* global Stripe */
// Formulario de tarjeta de Stripe con el sistema «Taller» (maqueta 3b · Pago).
//
// Stripe pinta la tarjeta en un iframe: no le llega el CSS de la página. Se le pasa el aspecto
// con la Appearance API al crear los Elements, leyendo los tokens --pg-* de la página (sin
// copiar colores). Además se oculta Link («Guardar mi información para un pago más rápido»):
// el pago es con tarjeta y sin guardar datos.
//
// payment_stripe crea los Elements dentro de _prepareInlineForm. Aquí se crea antes la instancia
// de Stripe (igual que Odoo) envuelta, para añadir esas opciones sin copiar su método.

import { StripeOptions } from "@payment_stripe/interactions/stripe_options";
import { patch } from "@web/core/utils/patch";

import { PaymentForm } from "@payment/interactions/payment_form";

const FONT_WEIGHTS = ["400", "600", "700"];

function token(name) {
    return getComputedStyle(document.documentElement).getPropertyValue(`--pg-${name}`).trim();
}

/** Aspecto Taller: campos blancos con borde Línea y radio 12, foco solo con borde Tinta. */
export function pegoteAppearance() {
    const tinta = token("tinta");
    const linea = token("linea");
    const need = token("need");
    return {
        theme: "stripe",
        variables: {
            colorPrimary: tinta,
            colorBackground: token("hundido"),
            colorText: tinta,
            colorTextSecondary: token("piedra"),
            colorTextPlaceholder: token("piedra"),
            colorDanger: need,
            colorIcon: token("piedra"),
            fontFamily: token("font") || "Nunito, system-ui, sans-serif",
            fontSizeBase: "15px",
            fontWeightNormal: "400",
            fontWeightMedium: "600",
            fontWeightBold: "700",
            borderRadius: token("r-control") || "12px",
            spacingUnit: "4px",
            focusBoxShadow: "none",
            focusOutline: "none",
        },
        rules: {
            ".Input": { border: `1px solid ${linea}`, boxShadow: "none", padding: "10px 12px" },
            ".Input:focus": { border: `1px solid ${tinta}`, boxShadow: "none", outline: "none" },
            ".Input--invalid": { border: `1px solid ${need}`, boxShadow: "none" },
            ".Label": { fontWeight: "600", fontSize: "14px", color: tinta },
            ".Error": { fontSize: "13px" },
            ".Tab, .Block, .PickerItem": { border: `1px solid ${linea}`, boxShadow: "none" },
            ".Tab:focus, .PickerItem:focus": { border: `1px solid ${tinta}`, boxShadow: "none" },
        },
    };
}

/**
 * Nunito de pegote_brand. Stripe solo carga fuentes por https: en local (http) el iframe se
 * queda con la fuente de sistema de la lista.
 */
export function pegoteFonts() {
    if (window.location.protocol !== "https:") {
        return [];
    }
    return FONT_WEIGHTS.map((weight) => ({
        family: "Nunito",
        weight,
        style: "normal",
        display: "swap",
        src: `url(${window.location.origin}/pegote_brand/static/fonts/nunito-latin-${weight}-normal.woff2)`,
    }));
}

/** Instancia de Stripe que crea sus Elements con el aspecto Taller y sin Link. */
export function withPegoteStyle(stripeJS) {
    return new Proxy(stripeJS, {
        get(target, property) {
            if (property === "elements") {
                return (options = {}) => {
                    const elements = target.elements({
                        ...options,
                        appearance: pegoteAppearance(),
                        fonts: pegoteFonts(),
                    });
                    return new Proxy(elements, {
                        get(elementsTarget, name) {
                            if (name === "create") {
                                return (type, elementOptions = {}) =>
                                    elementsTarget.create(
                                        type,
                                        type === "payment"
                                            ? {
                                                  ...elementOptions,
                                                  wallets: { ...(elementOptions.wallets || {}), link: "never" },
                                              }
                                            : elementOptions
                                    );
                            }
                            const value = elementsTarget[name];
                            return typeof value === "function" ? value.bind(elementsTarget) : value;
                        },
                    });
                };
            }
            const value = target[property];
            return typeof value === "function" ? value.bind(target) : value;
        },
    });
}

patch(PaymentForm.prototype, {
    async _prepareInlineForm(providerId, providerCode, paymentOptionId, paymentMethodCode, flow) {
        if (providerCode === "stripe" && flow !== "token" && !this.stripeJS && typeof Stripe !== "undefined") {
            const radio = document.querySelector('input[name="o_payment_radio"]:checked');
            const container = radio && this._getInlineForm(radio)?.querySelector('[name="o_stripe_element_container"]');
            if (container) {
                const values = JSON.parse(container.dataset.stripeInlineFormValues);
                this.stripeJS = withPegoteStyle(
                    Stripe(values.publishable_key, new StripeOptions()._prepareStripeOptions(container.dataset))
                );
            }
        }
        return super._prepareInlineForm(...arguments);
    },
});
