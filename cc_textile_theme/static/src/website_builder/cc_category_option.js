import { BaseOptionComponent } from "@html_builder/core/utils";

// Options for the "CC Category" block (see views/snippets/cc_blocks.xml).
//
// Only the tile shape is offered: everything else about a tile -- its image,
// its name, where it links -- is edited directly on the page, and the number
// of tiles is handled by cloning one (see cc_category_option_plugin.js).
// The shape is a class on the section and the aspect-ratio/radius live in
// SCSS, the same split the Key Images option uses, so it renders identically
// in the editor iframe and on the live site.
export class CcCategoryShapeOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcCategoryShapeOption";
    static selector = ".s_cc_category";
}

// Tile width, which on a scrolling strip is really "how many fit on screen".
export class CcCategorySizeOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcCategorySizeOption";
    static selector = ".s_cc_category";
}
