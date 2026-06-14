import { patch } from "@web/core/utils/patch";
import { DynamicSnippet } from "@website/snippets/s_dynamic_snippet/dynamic_snippet";

// Add a "Show variants" toggle to our Design Grid snippet. The generic grid
// dynamic snippet (website.s_dynamic_snippet) has no product-specific options,
// so we extend its search domain: when our snippet's `data-show-variants` is off
// we push the `hide_variants` marker, which website_sale's snippet filter turns
// into one card per product template instead of one per variant. Only affects
// our `.s_cc_design_grid` block; every other dynamic snippet is untouched.
patch(DynamicSnippet.prototype, {
    getSearchDomain() {
        const searchDomain = super.getSearchDomain(...arguments);
        if (this.el.classList.contains("s_cc_design_grid") && !this.el.dataset.showVariants) {
            searchDomain.push("hide_variants");
        }
        return searchDomain;
    },
    // Forward the chosen image quality so the card template fetches a smaller (or
    // larger) /web/image resolution. Only our Design Grid sets `data-image-size`;
    // every other dynamic snippet is untouched.
    getRpcParameters() {
        const params = super.getRpcParameters(...arguments);
        if (this.el.classList.contains("s_cc_design_grid")) {
            params.image_size = this.el.dataset.imageSize || "512";
        }
        return params;
    },
});
