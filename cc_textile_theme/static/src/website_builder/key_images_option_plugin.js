import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { SNIPPET_SPECIFIC } from "@html_builder/utils/option_sequence";
import { registry } from "@web/core/registry";
import { CcKeyImagesShapeOption } from "./key_images_option";

class CcKeyImagesOptionPlugin extends Plugin {
    static id = "ccKeyImagesOption";
    resources = {
        // Render the "Image Shape" select alongside the other snippet-specific
        // options of the Key Images snippet.
        builder_options: [withSequence(SNIPPET_SPECIFIC, CcKeyImagesShapeOption)],
    };
}

registry.category("website-plugins").add(CcKeyImagesOptionPlugin.id, CcKeyImagesOptionPlugin);
