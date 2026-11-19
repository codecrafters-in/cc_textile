import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("cc_textile_design_share_tour", {
    steps: () => [
        {
            content: "Open the Share on WhatsApp wizard",
            trigger: ".o_form_statusbar button:contains('Share on WhatsApp')",
            run: "click",
        },
        {
            content: "Wizard opens with the bundle preselected",
            trigger: ".modal .o_field_widget[name='bundle_ids']:contains('Design TT901')",
        },
        {
            content: "Close the wizard without sending",
            trigger: ".modal-footer button:contains('Cancel')",
            run: "click",
        },
        {
            content: "Wizard is closed",
            trigger: ".o_form_view:not(:has(.modal))",
        },
    ],
});
