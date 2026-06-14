import { BaseOptionComponent } from "@html_builder/core/utils";

// Adds a "Show variants" checkbox to the options panel of our Design Grid
// snippet. It stacks on top of the generic dynamic-snippet options (Filter /
// Template / Number of records), which keep working via the .s_dynamic_snippet
// class.
export class CcDesignGridOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcDesignGridOption";
    static selector = ".s_cc_design_grid";
}
