import { Plugin } from "@html_editor/plugin";
import { withSequence } from "@html_editor/utils/resource";
import { BuilderAction } from "@html_builder/core/builder_action";
import { SNIPPET_SPECIFIC, SNIPPET_SPECIFIC_END } from "@html_builder/utils/option_sequence";
import { registry } from "@web/core/registry";
import {
    CcBlockHeadingOption,
    CcCarouselWidthOption,
    CcImageShapeOption,
    CcRailLayoutOption,
    CcSlideContentOption,
    CcTileOption,
} from "./cc_blocks_option";

class CcBlocksOptionPlugin extends Plugin {
    static id = "ccBlocksOption";

    resources = {
        builder_options: [
            withSequence(SNIPPET_SPECIFIC, CcImageShapeOption),
            withSequence(SNIPPET_SPECIFIC, CcCarouselWidthOption),
            withSequence(SNIPPET_SPECIFIC, CcRailLayoutOption),
            withSequence(SNIPPET_SPECIFIC, CcBlockHeadingOption),
            withSequence(SNIPPET_SPECIFIC, CcTileOption),
            // After core's own per-slide options (background, filter, "make it
            // clickable"), which is where a slide's own settings belong.
            withSequence(SNIPPET_SPECIFIC_END, CcSlideContentOption),
        ],
        builder_actions: {
            CcToggleVisibleAction,
            CcSetTileUrlAction,
        },
        // This is what lets the user add a 7th category or a 5th price point:
        // declaring a tile as its own drop target gives it the clone / delete /
        // drag handles in the editor overlay. Same mechanism core uses for its
        // repeatable rows (see website timeline_images_option_plugin.js).
        // `.s_cc_category_item` is the pre-rebuild tile, still on saved pages.
        dropzone_selector: [
            { selector: ".s_cc_tile", dropNear: ".s_cc_tile" },
            { selector: ".s_cc_category_item", dropNear: ".s_cc_category_item" },
        ],
        // A rail runs sideways, so its move arrows have to be sideways too --
        // the default for a non-column element is vertical.
        is_movable_selector: [
            { selector: ".s_cc_tile", direction: "horizontal" },
            { selector: ".s_cc_category_item", direction: "horizontal" },
        ],
        // The tile's stretched link is deliberately empty (the tile itself is
        // the label), and the editor strips empty links on save unless told
        // they are legitimate -- without this, every tile silently loses its
        // link the first time the page is saved.
        legit_empty_link_predicates: (linkEl) => linkEl.matches("a.s_cc_tile_link"),
        // ...and it is set from the "Link" option, not from the link toolbar.
        immutable_link_selectors: ["a.s_cc_tile_link"],
    };
}

/**
 * Shows / hides a part of a block (its heading, subtitle or "view all" link)
 * by toggling `d-none` on it. Written as an action rather than a plain
 * `classAction` so that the checkbox reads the natural way round: ticked means
 * visible.
 */
export class CcToggleVisibleAction extends BuilderAction {
    static id = "ccToggleVisible";

    setup() {
        this.preview = false;
    }

    getTargetEl(editingElement, selector) {
        return selector ? editingElement.querySelector(selector) : null;
    }

    isApplied({ editingElement, params: { mainParam: selector } = {} }) {
        const el = this.getTargetEl(editingElement, selector);
        return !!el && !el.classList.contains("d-none");
    }

    apply({ editingElement, params: { mainParam: selector } = {} }) {
        this.getTargetEl(editingElement, selector)?.classList.remove("d-none");
    }

    clean({ editingElement, params: { mainParam: selector } = {} }) {
        this.getTargetEl(editingElement, selector)?.classList.add("d-none");
    }
}

/**
 * Reads / writes the href of a tile's stretched link. Modelled on core's
 * SetSlideAnchorUrlAction (carousel_slides_option_plugin.js): the link covers
 * the tile and is not editable text, so the panel is the only place it can be
 * set.
 */
export class CcSetTileUrlAction extends BuilderAction {
    static id = "ccSetTileUrl";

    setup() {
        this.preview = false;
    }

    getValue({ editingElement }) {
        return editingElement.querySelector("a.s_cc_tile_link")?.getAttribute("href") || "";
    }

    apply({ editingElement, value }) {
        let linkEl = editingElement.querySelector("a.s_cc_tile_link");
        if (!value) {
            linkEl?.removeAttribute("href");
            return;
        }
        if (!linkEl) {
            linkEl = editingElement.ownerDocument.createElement("a");
            linkEl.className = "s_cc_tile_link stretched-link o_not_editable";
            editingElement.appendChild(linkEl);
        }
        linkEl.setAttribute("href", value);
    }
}

registry.category("website-plugins").add(CcBlocksOptionPlugin.id, CcBlocksOptionPlugin);
