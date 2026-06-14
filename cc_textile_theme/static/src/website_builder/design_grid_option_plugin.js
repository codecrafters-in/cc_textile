import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { registry } from "@web/core/registry";
import {
    DYNAMIC_SNIPPET,
    setDatasetIfUndefined,
} from "@website/builder/plugins/options/dynamic_snippet_option_plugin";
import { CcDesignGridOption } from "./design_grid_option";

class CcDesignGridOptionPlugin extends Plugin {
    static id = "ccDesignGridOption";
    resources = {
        // Render right after the generic dynamic-snippet options.
        builder_options: [withSequence(DYNAMIC_SNIPPET, CcDesignGridOption)],
        on_snippet_dropped_handlers: this.onSnippetDropped.bind(this),
    };

    onSnippetDropped({ snippetEl }) {
        if (snippetEl.matches(CcDesignGridOption.selector)) {
            // Default to showing variants (matches Odoo's native product snippet).
            setDatasetIfUndefined(snippetEl, "showVariants", "true");
            // Default image quality to Medium (512px) -- the previous fixed size.
            setDatasetIfUndefined(snippetEl, "imageSize", "512");
        }
    }
}

registry.category("website-plugins").add(CcDesignGridOptionPlugin.id, CcDesignGridOptionPlugin);
