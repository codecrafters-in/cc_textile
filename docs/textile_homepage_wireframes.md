# Textile Website Homepage Wireframes

## Goal

Build a Myntra-style textile homepage in Odoo where the client can update images,
text, and links from the website editor. The page should send users to useful
shopping destinations such as Kurta, Bottom, Dupatta, Embroidery, Sets, Bundles,
New Arrivals, and similar merchandising groups.

## Source-Backed Odoo Fit

This is possible in Odoo 19 without replacing the website editor.

Relevant standard Odoo surfaces:

- `website_sale` provides ecommerce public categories through `product.public.category`.
- Standard category URLs are `/shop/category/<category-slug-id>`.
- Standard product listing and filtering stay under `/shop`.
- The editor already exposes ecommerce snippets:
  - `website_sale.s_dynamic_snippet_products` for product rails.
  - `website_sale.s_dynamic_snippet_category_list` for category rails/grids.
  - `website.s_ecomm_categories_showcase` for image-based category tiles.
- Odoo 19 category snippets use category cover images and category links.
- The local `cc_textile_b2b_product_visibility` addon already extends dynamic
  product snippets so customer-type and state visibility still apply.
- The local `cc_textile_set_builder` addon already creates website categories
  for `Sets` and `Bundles`.

## Recommended Data Setup

Use ecommerce public categories as the primary navigation object.

Suggested category tree:

```text
Shop
├── Kurta
├── Bottom
├── Dupatta
├── Embroidery
├── Sets
├── Bundles
├── New Arrivals
├── Best Sellers
└── Ready To Ship
```

Notes:

- `Kurta`, `Bottom`, `Dupatta`, `Embroidery`, `Sets`, and `Bundles` should be
  `product.public.category` records.
- `New Arrivals` can be a dynamic product snippet sorted by create date, not
  necessarily a real category.
- `Best Sellers` can use Odoo's standard "Recently Sold Products" dynamic
  filter if sales data is available.
- If the client wants manual control, create real public categories for
  `New Arrivals`, `Best Sellers`, and `Ready To Ship` too, then let staff assign
  products manually.

## Build Options

### Option 1: No-Code Odoo Editor Build

Use only existing Odoo snippets.

Sections:

1. Header with logo, search, shop menu, login/account, cart.
2. Hero carousel using `website.s_carousel`.
3. Category image grid using `website.s_ecomm_categories_showcase`.
4. Category list using `website_sale.s_dynamic_snippet_category_list`.
5. New arrivals using `website_sale.s_dynamic_snippet_products`.
6. Sets and bundles using separate product dynamic snippets filtered by category.
7. Footer.

Pros:

- Fastest.
- Fully editable by drag and drop.
- Lowest maintenance.

Cons:

- More manual work to make the design look premium.
- Category image blocks may need manual links and images.
- Harder to enforce one consistent brand layout.

Use this when the client needs quick launch and is comfortable editing page
sections manually.

### Option 2: Custom Textile Snippet Pack

Create a small custom addon, for example `cc_textile_homepage`, that adds
ready-made snippets:

- `Textile Hero Banner`
- `Textile Category Tiles`
- `Textile Collection Strip`
- `Textile Product Rail`
- `Textile Work/Fabric Grid`
- `Textile Promo Banner`

Each snippet should remain editable in Odoo:

- Images editable through the website editor.
- Text editable inline.
- Buttons and tile links editable from Odoo's link picker.
- Product rails still use standard dynamic filters and categories.

Pros:

- Best balance of premium UI and client editability.
- Gives the client reusable homepage blocks.
- Avoids fragile one-off page HTML.

Cons:

- Needs custom XML, SCSS, and possibly small builder option JavaScript.
- Slightly more upfront development.

Use this for the production-quality build.

### Option 3: Seeded Editable Homepage

Create one polished homepage template using standard snippets and custom CSS,
then let the client edit it later.

Pros:

- Looks good quickly.
- Still editable after installation.
- Less work than a full snippet pack.

Cons:

- Reusing the layout on other pages is weaker.
- Client can accidentally break layout if they heavily edit the seeded page.

Use this if budget or timeline is tighter, but the first impression must look
good.

### Option 4: Enterprise Theme First

Use Odoo Enterprise website/theme tooling for base styling, then add textile
homepage snippets only where needed.

Pros:

- Faster visual polish if a good theme exists.
- Good for non-technical editors.

Cons:

- Theme may still need custom textile category blocks.
- Enterprise does not remove the need for category/product data setup.

Use this if Enterprise is installed and the client is happy with a theme-based
visual direction.

## Recommended Approach

Use Option 2 for reusable long-term quality:

```text
cc_textile_homepage
├── views/snippets.xml
├── views/homepage_snippets.xml
├── static/src/scss/homepage.scss
├── static/src/img/snippets_thumbs/
└── __manifest__.py
```

The addon should not replace `website_sale`. It should add better textile
homepage building blocks on top of Odoo's editor.

## Final Snippet Architecture

After checking the Myntra women shopping pattern, the homepage should be
category-first, not text-first. Myntra's useful pattern is:

- top navigation by shopping department;
- big campaign carousel;
- dense category entry points;
- product rails for new/trending/sale items;
- brand/category filters as discovery shortcuts;
- mobile-first stacked scrolling sections.

The direct Myntra page returned a maintenance page during inspection, but the
indexed women shop data confirms the page is organized around categories,
brands, prices, colors, discounts, and large product grids. For our Odoo build,
that means homepage snippets should push users into `/shop/category/...`,
brand/category landing pages, or dynamic product rails.

Create one addon:

```text
cc_textile_homepage
├── __manifest__.py
├── views/snippets.xml
├── views/homepage_snippets.xml
├── static/src/scss/homepage.scss
├── static/src/img/placeholders/
└── static/src/img/snippets_thumbs/
```

### Required Snippets

Build 7 required snippets.

1. `Textile Campaign Carousel`

   Purpose: top hero carousel like Myntra campaign banners.

   Editor behavior:

   - Client can replace slide images.
   - Client can edit heading/subheading/button text.
   - Client can manually set each button link.
   - Default slides should link to New Arrivals, Sets, Bundles, and Ready Stock.

   Desktop:

   - full-width image banner;
   - 3 to 5 slides;
   - restrained text overlay;
   - clear CTA buttons.

   Mobile:

   - single slide visible;
   - image ratio closer to square/tall banner;
   - compact text;
   - swipe-friendly carousel.

2. `Textile Quick Category Rail`

   Purpose: maximum category access near the top, like app-style category
   shortcuts.

   Editor behavior:

   - Client can edit icon/image, title, and link for each item.
   - Default items: Kurta, Bottom, Dupatta, Embroidery, Sets, Bundles, New
     Arrivals, Ready To Ship.

   Desktop:

   - 8 to 12 compact category tiles in one row or wrapped row.

   Mobile:

   - horizontal scroll rail;
   - no text wrapping;
   - 4 to 5 items visible at a time.

3. `Textile Category Mega Grid`

   Purpose: large image-led category discovery.

   Editor behavior:

   - Client can replace images and links manually.
   - Layout supports 4, 6, 8, or 12 blocks.
   - Default links point to public categories.

   Desktop:

   - first tile can be larger;
   - remaining tiles in a tight grid;
   - category name over image.

   Mobile:

   - 2-column image grid;
   - consistent fixed aspect ratio;
   - no overlapping text.

4. `Textile Product Rail`

   Purpose: reusable product carousel/rail for New Arrivals, Trending, Best
   Sellers, Ready Stock, Sets, and Bundles.

   Editor behavior:

   - Uses Odoo dynamic product filters where possible.
   - Client selects filter/category from the editor.
   - Product cards are not manually edited one by one.

   Desktop:

   - 5 or 6 products visible.

   Mobile:

   - horizontal product scroll;
   - 2 product cards visible.

   Important:

   - This should reuse `website_sale.s_dynamic_snippet_products`.
   - Keep compatibility with `cc_textile_b2b_product_visibility`, because it
     already filters dynamic snippet products by customer type and state.

5. `Textile Brand Rail`

   Purpose: optional brand discovery, because the Myntra women page is also
   brand-heavy.

   Editor behavior:

   - Client can add logo/image, brand name, and link manually.
   - Links can go to `/shop?search=BrandName`, a category page, or a custom
     brand landing page.

   Desktop:

   - logo circles or compact image cards.

   Mobile:

   - horizontal scroll rail.

   Note:

   - If the client does not maintain brands in Odoo yet, keep this as manual
     editable blocks first.
   - Later we can make it dynamic if a real brand field is added.

6. `Textile Work/Fabric Grid`

   Purpose: add textile-specific shopping shortcuts beyond normal categories.

   Editor behavior:

   - Client can edit labels and links manually.
   - Default items: Cotton, Rayon, Silk, Printed, Embroidery, Chikankari, Daily
     Wear, Party Wear.

   Desktop:

   - 8 shortcuts in a 4-column grid.

   Mobile:

   - 2-column grid.

   Note:

   - Keep this static first because these shortcuts may later become categories,
     attributes, tags, or search/filter URLs depending on client data quality.

7. `Textile Promo Tile Strip`

   Purpose: promotional blocks for Sets, Bundles, festive edits, embroidery,
   sale, or wholesale deals.

   Editor behavior:

   - Client can edit image, text, and link.
   - Supports 2, 3, or 4 tiles.

   Desktop:

   - large editorial tiles.

   Mobile:

   - stacked or horizontal scroll depending on block count.

### Optional Snippets

Add these only if the client wants a richer homepage.

8. `Textile Trust / Buyer Access Strip`

   Purpose: explain wholesale access without making the homepage text-heavy.

   Use cases:

   - Approved buyer catalog.
   - Order without online payment.
   - Watermarked images.
   - Business registration.

9. `Textile Lookbook / Collection Story`

   Purpose: editorial section for seasonal drops.

   Use cases:

   - Festive Collection.
   - Wedding Edit.
   - Cotton Summer Edit.
   - Embroidery Focus.

## Final Homepage Composition

Use this default first-time homepage order:

```text
1. Header / menu / search / cart
2. Textile Campaign Carousel
3. Textile Quick Category Rail
4. Textile Category Mega Grid
5. Textile Product Rail: New Arrivals
6. Textile Promo Tile Strip: Sets + Bundles + Ready Stock
7. Textile Product Rail: Sets
8. Textile Work/Fabric Grid
9. Textile Brand Rail
10. Textile Product Rail: Bundles / Ready Stock
11. Textile Product Rail: Trending / Best Sellers
12. Footer
```

This gives the client a Myntra-like page while staying compatible with Odoo:

- static image/link sections are editable manually;
- product sections remain dynamic;
- category links stay standard Odoo shop/category links;
- B2B product visibility continues to work;
- mobile does not need a separate page.

## How The Snippets Are Added In Odoo

The addon should inherit `website.snippets` and add the snippets under the
Catalog group.

Implementation shape:

```xml
<template id="snippets" inherit_id="website.snippets">
    <xpath expr="//snippets[@id='snippet_structure']" position="inside">
        <t t-snippet="cc_textile_homepage.s_textile_campaign_carousel"
           string="Textile Campaign Carousel"
           group="catalog"/>
        <t t-snippet="cc_textile_homepage.s_textile_quick_category_rail"
           string="Textile Quick Category Rail"
           group="catalog"/>
        <t t-snippet="cc_textile_homepage.s_textile_category_mega_grid"
           string="Textile Category Mega Grid"
           group="catalog"/>
        <t t-snippet="cc_textile_homepage.s_textile_product_rail"
           string="Textile Product Rail"
           group="catalog"/>
        <t t-snippet="cc_textile_homepage.s_textile_brand_rail"
           string="Textile Brand Rail"
           group="catalog"/>
        <t t-snippet="cc_textile_homepage.s_textile_work_fabric_grid"
           string="Textile Work/Fabric Grid"
           group="catalog"/>
        <t t-snippet="cc_textile_homepage.s_textile_promo_tile_strip"
           string="Textile Promo Tile Strip"
           group="catalog"/>
    </xpath>
</template>
```

For `Textile Product Rail`, the first implementation can either:

- wrap the standard `website_sale.s_dynamic_snippet_products` with better
  default classes; or
- simply document that admins should drag Odoo's standard `Products` dynamic
  snippet into the page.

Best production choice: create a textile preset wrapper so the client sees one
consistent textile product rail block.

## First-Time Setup Workflow

1. Install `cc_textile_homepage`.
2. Create public categories:
   - Kurta
   - Bottom
   - Dupatta
   - Embroidery
   - Sets
   - Bundles
   - New Arrivals
   - Ready To Ship
3. Add cover images to categories.
4. Publish products and assign public categories.
5. Open Website Editor on the homepage.
6. Drag snippets in the final homepage order.
7. Replace placeholder images.
8. Update tile links manually.
9. Configure product rails:
   - Newest Products for New Arrivals.
   - Category-filtered products for Sets.
   - Category-filtered products for Bundles.
   - Recently Sold Products for Trending/Best Sellers.
10. Configure the Work/Fabric grid links if using category, search, or filter
    URLs.
11. Test desktop and mobile views before handoff.

## Final Decision

Build 7 required snippets now and keep 2 optional snippets available for later.
Do not build separate desktop and mobile snippets. Build one responsive snippet
system where each block has mobile-specific CSS behavior.

This is the best fit for the current Odoo system because the client gets a
premium first homepage, but future updates remain inside the Odoo drag-and-drop
editor.

## Desktop Wireframe A: Myntra-Style Retail Homepage

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ LOGO        Kurta  Bottom  Dupatta  Sets  Bundles  New Arrivals     Search  │
│                                                              Account  Cart   │
├──────────────────────────────────────────────────────────────────────────────┤
│                                                                              │
│  FULL-WIDTH HERO / CAROUSEL                                                   │
│  "Fresh wholesale ethnic wear"                                                 │
│  [Shop New Arrivals] [View Sets]                                               │
│  Background: model/product/category image                                      │
│                                                                              │
├──────────────────────────────────────────────────────────────────────────────┤
│  SHOP BY CATEGORY                                                             │
│  ┌────────────┐ ┌────────────┐ ┌────────────┐ ┌────────────┐ ┌────────────┐ │
│  │ Kurta      │ │ Bottom     │ │ Dupatta    │ │ Embroidery │ │ Sets       │ │
│  │ image      │ │ image      │ │ image      │ │ image      │ │ image      │ │
│  └────────────┘ └────────────┘ └────────────┘ └────────────┘ └────────────┘ │
│  Each tile links to /shop/category/...                                        │
├──────────────────────────────────────────────────────────────────────────────┤
│  NEW ARRIVALS                                                  View all       │
│  [Product] [Product] [Product] [Product] [Product] [Product]                 │
├──────────────────────────────────────────────────────────────────────────────┤
│  SETS AND BUNDLES                                                             │
│  ┌──────────────────────────────┐ ┌──────────────────────────────┐           │
│  │ Ready Sets                   │ │ Wholesale Bundles            │           │
│  │ [Explore Sets]               │ │ [Explore Bundles]            │           │
│  └──────────────────────────────┘ └──────────────────────────────┘           │
├──────────────────────────────────────────────────────────────────────────────┤
│  TRENDING NOW                                                  View all       │
│  [Product] [Product] [Product] [Product]                                      │
├──────────────────────────────────────────────────────────────────────────────┤
│  FOOTER: contact, policies, social links, business registration/login         │
└──────────────────────────────────────────────────────────────────────────────┘
```

Best for B2C/B2B mixed catalogs where homepage browsing must feel like a
fashion storefront.

## Desktop Wireframe B: Wholesale Buyer Homepage

```text
┌──────────────────────────────────────────────────────────────────────────────┐
│ LOGO       Catalog  Sets  Bundles  Ready Stock  Orders              Search   │
├──────────────────────────────────────────────────────────────────────────────┤
│  HERO: "Build textile orders faster"                                          │
│  [Browse Catalog] [Login / Register]                                          │
├──────────────────────────────────────────────────────────────────────────────┤
│  QUICK BUY CATEGORIES                                                         │
│  Kurta | Bottom | Dupatta | Embroidery | Sets | Bundles | Ready To Ship       │
├──────────────────────────────────────────────────────────────────────────────┤
│  READY TO SHIP                                                View all        │
│  [Product card with stock signal] [Product] [Product] [Product]              │
├──────────────────────────────────────────────────────────────────────────────┤
│  BUILD COMPLETE LOOKS                                                         │
│  Large tile: Sets                                                              │
│  Large tile: Bundles                                                           │
├──────────────────────────────────────────────────────────────────────────────┤
│  RECENTLY VIEWED / RECOMMENDED FOR YOU                                        │
│  Personalized product rail after customer login                               │
└──────────────────────────────────────────────────────────────────────────────┘
```

Best for approved wholesale customers who place repeat orders.

## Mobile Wireframe

```text
┌────────────────────────────┐
│ LOGO      Search     Cart  │
├────────────────────────────┤
│ Horizontal category chips   │
│ Kurta Bottom Dupatta Sets   │
├────────────────────────────┤
│ Hero image                  │
│ [Shop Now]                  │
├────────────────────────────┤
│ Shop by Category            │
│ ┌────────┐ ┌────────┐       │
│ │Kurta   │ │Bottom  │       │
│ └────────┘ └────────┘       │
│ ┌────────┐ ┌────────┐       │
│ │Dupatta │ │Sets    │       │
│ └────────┘ └────────┘       │
├────────────────────────────┤
│ New Arrivals                │
│ horizontal product scroll   │
├────────────────────────────┤
│ Sets / Bundles promo tiles  │
├────────────────────────────┤
│ Footer                      │
└────────────────────────────┘
```

## Link Strategy

Use stable Odoo URLs:

```text
Kurta        -> /shop/category/kurta-<id>
Bottom       -> /shop/category/bottom-<id>
Dupatta      -> /shop/category/dupatta-<id>
Embroidery   -> /shop/category/embroidery-<id>
Sets         -> /shop/category/sets-<id>
Bundles      -> /shop/category/bundles-<id>
New Arrivals -> /shop?order=create_date desc
All Products -> /shop
```

For `New Arrivals`, prefer the standard dynamic product snippet instead of
depending only on a URL sort. If a URL is required, validate the exact shop sort
parameter in the running Odoo database because sort keys are website-configured.

## Editor Rules For Client

The homepage should be safe for non-technical edits:

- Client can replace tile images.
- Client can edit titles like `Kurta`, `Dupatta`, `Sets`.
- Client can update button text.
- Client can update links using the Odoo link picker.
- Client should not edit product-card HTML directly.
- Product rails should be managed through products, categories, publish status,
  and sequence rather than by manually duplicating cards.

## Build Checklist

1. Create or clean ecommerce public categories.
2. Assign products, set products, and bundle products to public categories.
3. Add category cover images.
4. Confirm customer visibility rules still apply to snippets.
5. Build the homepage using either standard snippets or `cc_textile_homepage`.
6. Configure product rails:
   - New Arrivals
   - Sets
   - Bundles
   - Best Sellers or Trending
7. Test as:
   - public user
   - unapproved portal user
   - approved customer type A
   - approved customer type B
8. Test mobile editor output.
9. Confirm every image tile link reaches a real shop/category page.

## Final Recommendation

For a serious client site, build `cc_textile_homepage` as a small snippet pack
and seed the first homepage from it. That gives a polished storefront while
preserving Odoo's drag-and-drop editing model.
