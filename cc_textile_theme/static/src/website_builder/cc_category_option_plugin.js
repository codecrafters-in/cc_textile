import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { SNIPPET_SPECIFIC } from "@html_builder/utils/option_sequence";
import { registry } from "@web/core/registry";
import { CcCategoryShapeOption, CcCategorySizeOption } from "./cc_category_option";

class CcCategoryOptionPlugin extends Plugin {
    static id = "ccCategoryOption";
    resources = {
        builder_options: [
            withSequence(SNIPPET_SPECIFIC, CcCategoryShapeOption),
            withSequence(SNIPPET_SPECIFIC, CcCategorySizeOption),
        ],
        // This is what lets the user "add 4-5-6" categories: declaring a tile
        // as its own drop target gives it the clone / delete / drag handles in
        // the editor overlay, so a new category is one duplicate away and the
        // strip can be reordered by dragging. Same mechanism core uses for its
        // repeatable rows (see website timeline_images_option_plugin.js).
        dropzone_selector: {
            selector: ".s_cc_category_item",
            dropNear: ".s_cc_category_item",
        },
        // The strip scrolls sideways, so the move arrows have to be sideways
        // too -- the default for a non-column element is vertical.
        is_movable_selector: {
            selector: ".s_cc_category_item",
            direction: "horizontal",
        },
    };
}

registry.category("website-plugins").add(CcCategoryOptionPlugin.id, CcCategoryOptionPlugin);
