import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("cc_textile_bundle_feedback_tour", {
    steps: () => [
        {
            content: "Design No is shown on the bundle form",
            trigger: ".o_field_widget[name='design_no']:contains('TT901'), .o_field_widget[name='design_no'] input:value('TT901')",
        },
        {
            content: "Price / Set is shown on the bundle form",
            trigger: ".o_field_widget[name='price_per_set']:contains('500')",
        },
        {
            content: "Duplicate the bundle in the builder",
            trigger: ".o_form_statusbar button:contains('Duplicate in Builder')",
            run: "click",
        },
        {
            content: "Builder opens with the design number prefilled",
            trigger: ".o_cc_bc .o_cc_bc_field:has(label:contains('Design No')) input:value('TT901')",
        },
        {
            content: "Warning lists the bundle already using the design",
            trigger: ".o_cc_bc .o_cc_bc_design_warning:contains('TT901') a:contains('Design TT901')",
        },
    ],
});
