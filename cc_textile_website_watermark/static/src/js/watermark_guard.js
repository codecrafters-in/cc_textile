/** @odoo-module **/

import { registry } from "@web/core/registry";
import { Interaction } from "@web/public/interaction";

class CCTextileWatermarkGuard extends Interaction {
    static selector = ".cc_textile_watermarked_image";
    dynamicContent = {
        _root: {
            "t-on-contextmenu.prevent": () => {},
            "t-on-dragstart.prevent": () => {},
        },
    };
}

registry.category("public.interactions").add("cc_textile_website_watermark.guard", CCTextileWatermarkGuard);
