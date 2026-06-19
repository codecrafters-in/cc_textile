import { BaseOptionComponent } from "@html_builder/core/utils";

// Adds an "Image Shape" selector to the standard "Key Images" snippet
// (website.s_key_images). The chosen shape only toggles a class on the section;
// the actual aspect-ratio + cropping is handled by frontend SCSS
// (scss/key_images.scss) so it renders both in the editor iframe and on the
// live site. This lets users show the category images as a square, a horizontal
// rectangle or a (modelling-style) vertical rectangle instead of only square.
export class CcKeyImagesShapeOption extends BaseOptionComponent {
    static template = "cc_textile_theme.CcKeyImagesShapeOption";
    static selector = ".s_key_images";
}
