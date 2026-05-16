/** @odoo-module **/

import { rpc } from "@web/core/network/rpc";
import { WebClient } from "@web/webclient/webclient";
import { Component, onWillStart, useState } from "@odoo/owl";

export class CcTextileLicenseWarning extends Component {
    static template = "cc_textile_license_guard.LicenseWarning";
    static props = {};

    setup() {
        this.state = useState({
            show_warning: false,
        });
        onWillStart(async () => {
            try {
                const status = await rpc("/cc_textile/license/status", {});
                Object.assign(this.state, status);
            } catch {
                this.state.show_warning = false;
            }
        });
    }
}

Object.assign(WebClient.components, { CcTextileLicenseWarning });
