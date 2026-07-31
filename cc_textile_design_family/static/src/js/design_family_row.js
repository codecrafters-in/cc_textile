import { Interaction } from "@web/public/interaction";
import { registry } from "@web/core/registry";

// Navigation is plain <a href>, so the row works with JS disabled. This only
// scrolls the current product's square into view when the strip overflows --
// with a dozen colourways the active one would otherwise start off-screen.
export class CcTextileDesignFamilyRow extends Interaction {
    static selector = ".cc_textile_design_family_list";

    start() {
        const activeEl = this.el.querySelector(".cc_textile_design_family_item.active");
        if (activeEl && this.el.scrollWidth > this.el.clientWidth) {
            activeEl.scrollIntoView({ block: "nearest", inline: "center" });
        }
    }
}

registry
    .category("public.interactions")
    .add("cc_textile_design_family.thumbnail_row", CcTextileDesignFamilyRow);
