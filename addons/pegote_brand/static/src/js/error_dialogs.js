import { _t } from "@web/core/l10n/translation";
import { Dialog } from "@web/core/dialog/dialog";
import {
    ClientErrorDialog,
    ErrorDialog,
    NetworkErrorDialog,
    RedirectWarningDialog,
    RPCErrorDialog,
    WarningDialog,
} from "@web/core/errors/error_dialogs";
import { patch } from "@web/core/utils/patch";

import { BRAND_NAME } from "./brand";

/**
 * Títulos de los diálogos de error sin "Odoo" (backend y portal).
 * Las clases estándar fijan "Odoo Error", "Odoo Server Error", "Odoo Warning"…
 */
Dialog.defaultProps.title = BRAND_NAME;
ErrorDialog.title = _t("Error");
ClientErrorDialog.title = _t("Client Error");
NetworkErrorDialog.title = _t("Network Error");

const RPC_TITLES = {
    server: _t("Server Error"),
    script: _t("Client Error"),
    network: _t("Network Error"),
};

patch(RPCErrorDialog.prototype, {
    inferTitle() {
        super.inferTitle(...arguments);
        if (this.title && /odoo/i.test(this.title)) {
            this.title = (RPC_TITLES[this.props.type] || _t("Error")).toString();
        }
    },
});

patch(WarningDialog.prototype, {
    inferTitle() {
        const title = super.inferTitle(...arguments);
        return /odoo/i.test(title) ? _t("Warning").toString() : title;
    },
});

patch(RedirectWarningDialog.prototype, {
    setup() {
        super.setup(...arguments);
        if (/odoo/i.test(this.title)) {
            this.title = _t("Warning").toString();
        }
    },
});
