# CC Blocks — CC Carousel & CC Category

Two mobile-first building blocks built from the client's reference screenshot.
Drag them from **Website → Edit → Blocks**; searching `cc` finds both.

Everything in them is typed in the editor — there is no product or category
data behind them, so they can be used on any page and link anywhere.

---

## CC Carousel

A small **square** banner slider (the reference banner is 642 × 645), rounded
corners, dots overlaid at the bottom, and copy laid over a dark wash.

On a phone it fills the width. On a desktop it stays the same size, centred and
capped at 520px, so the block reads the same on both instead of stretching into
a wide letterbox.

**Editing it**

It is a standard Odoo carousel, so all the usual slide options are there with
nothing custom: select a slide and use **Add Slide / Remove Slide** in the
options panel; the section itself has arrows, indicators, autoplay speed and
per-slide background image + filter.

The text ladder on each slide is: eyebrow → title → lead → one line of copy →
button. Delete any line you don't want; they are ordinary editable paragraphs.

> **One thing not to do:** don't wrap the slider in a column or a container in
> the HTML. Odoo binds the carousel options with `applyTo: ":scope > .carousel"`
> — the slider has to stay a *direct child* of the section, or every slide
> option silently disappears from the panel.

**Known difference from the reference:** the reference shows slivers of the
previous and next banners peeking at the left and right edges. That is not
possible with a Bootstrap carousel, which sets every non-active slide to
`display: none`. Getting the peek would mean replacing the carousel with a
scroll-snap track and losing the built-in Add Slide / autoplay / indicator
options. The built-in options were judged the better trade.

---

## CC Category

A horizontally scrolling strip of clickable tiles: an image with its name
underneath. Four fit across a phone, so the fifth is half-visible and the strip
reads as scrollable. On a desktop the tiles take a fixed width and centre
themselves, and stop scrolling once they all fit.

**Adding categories**

Select a tile and use the **duplicate** handle, then change its image, retype
the name and set its link. There is no limit — 4, 5, 6, as many as you like.
Tiles can also be dragged sideways to reorder, and deleted with the bin handle.

**Options** (select the block, not a tile):

| Option | Values |
|---|---|
| Tile Shape | Rounded square (default) · Circle · Portrait · No frame |
| Tiles per Screen | 3 · 4 (default) · 5 |

*No frame* is the closest to the reference: it drops the crop and the tint and
shows the whole image, which suits cut-out product shots on a plain background.

**Links** — point a tile anywhere. A filtered shop URL is usually what you
want; see `HOMEPAGE.md` for the URL patterns.

---

## Where the code lives

| Part | File |
|---|---|
| Markup for both blocks | `views/snippets/cc_blocks.xml` |
| Styling | `static/src/scss/cc_blocks.scss` |
| Tile shape / count options, and the clone-drag-delete handles | `static/src/website_builder/cc_category_option*.js` |

The clone/reorder handles come from the `dropzone_selector` +
`is_movable_selector` resources — the same mechanism core uses for its own
repeatable rows (see `website/static/src/builder/plugins/timeline_images_option_plugin.js`).

The older **Textile Hero Carousel** and **Textile Fabric Rail** blocks in
`cc_textile_homepage` are untouched and still in the panel; these sit alongside
them.
