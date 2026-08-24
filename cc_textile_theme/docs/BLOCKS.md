# CC Blocks — CC Carousel, CC Category, CC Price Rail

Three mobile-first building blocks from the client's reference screenshots.
Drag them from **Website → Edit → Blocks**; searching `cc` finds all three.

Everything in them is typed in the editor — there is no product or category
data behind them, so they can be used on any page and link anywhere.

They are built on Odoo's own snippet anatomy rather than on free-form markup,
because that anatomy is what the builder binds its options to. Two rules carry
most of the weight:

* **A slide's copy is a Bootstrap column** (`.container > .row >
  .carousel-content.col-*`), never an absolutely positioned box. The column is
  what makes the text editable and gives it width and position options.
* **A tile is a `div` with an `o_not_editable` stretched link inside**, never an
  `<a>` wrapper. The whole tile is still clickable on the live site, but in the
  editor a click selects the *tile* — its image, its text, its Link option —
  instead of opening the link toolbar.

---

## Shared options

Every CC block speaks the same vocabulary, and each option is one class on the
`<section>`, read by `static/src/scss/cc_blocks.scss`.

| Option | Values | Class |
|---|---|---|
| Image Shape | Square 1:1 · Landscape 4:3 · Wide 16:9 · Portrait 3:4 · Tall 9:16 · Free | `cc_ar_*` |
| Image Shape → On Mobile | same list, or *Same as desktop* | `cc_mar_*` |
| Heading / Subtitle / "View all" link | on · off | `d-none` |

"On Mobile" is what lets one block be a wide 16:9 hero on a laptop and a square
on a phone — the shape below the `md` breakpoint is set independently.

---

## CC Carousel

A banner slider. Full width by default (the usual desktop hero); switch it to
**Phone width** to get the app-style boxed banner from the reference, or **Page
container** to line it up with the rest of the page.

**Options on the section**

| Option | Values |
|---|---|
| Width | Phone width · Page container · Full width (default) |
| Image Shape / On Mobile | see above — defaults to 16:9 on desktop, 1:1 on phones |

**Options on a slide** (click the slide, not the section)

| Option | Values |
|---|---|
| Text Box Width | Narrow · Half · Wide · Full |
| Text Box · Across | Left · Center · Right |
| Text Box · Down | Top · Middle · Bottom |
| Layout | Column (default) · **Grid** — free drag-and-drop |

**Dragging the text box freely**

Select the slide and set **Layout → Grid**. The copy becomes a grid box you drag
and resize anywhere on the banner, exactly as on a standard Odoo carousel — that
option is core's (`LayoutOption` already covers
`section.s_carousel_wrapper .carousel-item`); it simply had nothing to work with
while the copy was an absolute box with no row inside it.

Two things here make it behave on a banner rather than on a plain section: in
grid mode the slide's container drops back to a plain block, and the grid
stretches to the slide's full height — otherwise the drag canvas would only be
as tall as the copy, which reads as "it won't move". Drag a box below the
banner's shape and it clips, because the shape is fixed: pick a taller shape, or
**Free (content)**, if the copy needs the room.

**Text Box Width / Across / Down** belong to the column layout and go quiet in
grid mode, where the drag decides the position instead.

Plus everything core gives a carousel with no code of ours: **Add / Remove
Slide**, arrows, indicators, transition, autoplay speed, per-slide background
image and filter, and **Make it clickable** with its own URL.

The text ladder on each slide is: eyebrow → title → lead → one line of copy →
button. Delete any line you don't want; they are ordinary editable paragraphs.

> **One thing not to do:** don't wrap the slider in a column or a container in
> the HTML. Odoo binds the carousel options with `applyTo: ":scope > .carousel"`
> — the slider has to stay a *direct child* of the section, or every slide
> option silently disappears from the panel. That is why the width is a class on
> the section instead.

**Known difference from the reference:** the reference shows slivers of the
previous and next banners peeking at the left and right edges. That is not
possible with a Bootstrap carousel, which sets every non-active slide to
`display: none`. Getting the peek would mean replacing the carousel with a
scroll-snap track and losing the built-in Add Slide / autoplay / indicator
options. The built-in options were judged the better trade.

---

## CC Category

Clickable category tiles: an image with its name underneath, as a swipe strip or
as a grid.

| Option | Values |
|---|---|
| Layout | Scroll sideways (default) · Grid (wraps) |
| Per Row | 2 – 8 (on a scrolling strip: how many fit on screen) |
| Per Row (mobile) | 1 – 5 |
| Tile Frame | Rounded · Circle · Square corners · No frame |

Six tiles with *Grid* + *Per Row 3* is the "3 up, 3 down" layout; the same six
with *Scroll sideways* + *Per Row 4* is the phone strip where the fifth tile
peeks in and invites a swipe.

**Adding categories** — select a tile and use the **duplicate** handle, then
change its image, retype the name and set its **Link**. Tiles drag sideways to
reorder and delete with the bin handle. There is no limit.

*No frame* drops the crop and the tint and shows the whole image, which suits
cut-out product shots on a plain background.

---

## CC Price Rail

The price-point strip every Indian storefront runs on its home page: **Under
₹199 / ₹299 / ₹499 / ₹999**. Same tile anatomy and the same layout options as CC
Category, plus a price plate over the image — both its lines ("Under", "₹199")
are editable text.

Each tile links to the shop's own price filter (`/shop?max_price=199`), so no
new controller is involved and the result page keeps every other shop filter.

> **Caveat worth knowing.** That filter reads the product's *list price*, which
> for a Set Builder bundle is the price of the whole set, not the per-piece
> price the cards show (see `project_shop_price_vocabulary`). A ₹199/pc bundle
> of 4 pieces has a ₹796 list price and will not show under `max_price=199`.
> Point a tile somewhere else from its **Link** option if that matters, or ask
> for a per-piece filter to be added to the shop controller.

---

## Where the code lives

| Part | File |
|---|---|
| Markup for all three blocks + the shared heading | `views/snippets/cc_blocks.xml` |
| Styling (ratios, rail/grid, tiles, carousel) | `static/src/scss/cc_blocks.scss` |
| Options panel + clone-drag-delete handles | `static/src/website_builder/cc_blocks_option*.js` |

The clone/reorder handles come from the `dropzone_selector` +
`is_movable_selector` resources — the same mechanism core uses for its own
repeatable rows (see `website/static/src/builder/plugins/timeline_images_option_plugin.js`).

Two details in the plugin are load-bearing and easy to lose:

* `legit_empty_link_predicates` — a tile's stretched link is deliberately empty,
  and the editor strips empty links on save unless told they are legitimate.
  Without it every tile loses its link the first time the page is saved.
* `immutable_link_selectors` — keeps the link toolbar off that link, so it is
  set from the **Link** option and nowhere else.

Blocks saved before this rebuild keep working: the old tile classes
(`s_cc_category_item`, `s_cc_category_rail`, the `s_cc_category_*` shapes) and
the old absolutely-positioned carousel copy box are still styled, and the old
Design Grid `cc_grid_shape_*` classes still apply — all at zero specificity, so
re-picking a shape today wins over whatever the page was saved with.

The older **Textile Hero Carousel** and **Textile Fabric Rail** blocks in
`cc_textile_homepage` are untouched and still in the panel; these sit alongside
them.
