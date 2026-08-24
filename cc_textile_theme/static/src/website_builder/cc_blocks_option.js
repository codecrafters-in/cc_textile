import { BaseOptionComponent } from "@html_builder/core/utils";

// Options panel for the CC blocks (see views/snippets/cc_blocks.xml).
//
// Everything here is a class on the <section> plus the SCSS that reads it, the
// same split core uses for its own shape options, so a choice renders the same
// in the editor iframe and on the live site.

// Shared by every CC block: the image ratio, once for desktop and once for
// phones, because the reference is a wide banner on a laptop and a square on a
// phone -- the same block has to be both.
export class CcImageShapeOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcImageShapeOption";
    static selector = ".s_cc_carousel_wrapper, .s_cc_rail_block, .s_cc_design_grid";
}

// The heading every storefront section is introduced by ("Shop by Category",
// "Deals by Budget"). Editable in place; these only switch its parts on and off.
export class CcBlockHeadingOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcBlockHeadingOption";
    static selector = ".s_cc_rail_block";
}

// How the tiles are laid out: a swipe strip or a wrapping grid, and how many
// fit across -- counted separately for desktop and phone.
export class CcRailLayoutOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcRailLayoutOption";
    static selector = ".s_cc_rail_block";
}

// One tile. Its image and its text are edited on the page; the only thing that
// needs a panel is where it links, since the stretched link is not editable.
export class CcTileOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcTileOption";
    static selector = ".s_cc_tile";
}

// Carousel frame: phone-width (the app reference), page container, or
// edge-to-edge -- which is what a desktop hero wants.
export class CcCarouselWidthOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcCarouselWidthOption";
    static selector = ".s_cc_carousel_wrapper";
}

// Per slide: how wide the text box is and where it sits on the banner. The box
// is a real Bootstrap column, so these are plain column / flex classes.
export class CcSlideContentOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcSlideContentOption";
    static selector = ".s_cc_carousel .carousel-item";
}
