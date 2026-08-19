# Homepage — editing guide

The homepage content lives **in the database**, on the website's own copy of the
`website.homepage` view, inside `<div id="wrap" class="oe_structure">`. That is
the same place the website builder writes to, so everything on the page —
headings, body copy, images, buttons and links — is editable from
**Website ▸ Edit** with no code change and no module upgrade.

The module ships the same layout as a set of reusable blocks. They are only a
starting point; once the page is seeded, the module no longer drives it.

---

## Editing the page

| I want to…                | Do this in **Website ▸ Edit**                                       |
| ------------------------- | ------------------------------------------------------------------- |
| Change a heading or a caption | Click the text and type.                                          |
| Replace a photo           | Double-click the image ▸ *Replace media* (upload or pick a library image). |
| Change where a tile links | Click the tile ▸ the link toolbar appears ▸ paste the new URL.       |
| Add / remove a hero slide | Select the hero ▸ the carousel options in the right panel.           |
| Reorder or delete a block | Drag the block by its handle, or use the trash icon.                 |
| Add a block back          | **Blocks** panel ▸ search "Textile" — all eight blocks are listed.   |
| Show real products        | Select a *Product Carousel* ▸ pick a **Filter** and **Template**.    |

Save, and that's it — nothing needs to be deployed.

---

## Shop URLs for the tiles

Every tile ships pointing at `/shop`. Replace the URL with a filtered one so the
right products are already selected when a buyer lands there.

| Filter                | URL                                                     |
| --------------------- | ------------------------------------------------------- |
| A public category     | `/shop/category/<name>-<id>` — e.g. `/shop/category/sarees-4` |
| Free-text search      | `/shop?search=cotton kurti`                             |
| Sort order            | `/shop?order=publish_date+desc`                         |
| Price band            | `/shop?min_price=200&max_price=800`                     |
| One attribute value   | `/shop?attribute_values=<attribute_id>-<value_id>`      |
| Several values of one attribute | `/shop?attribute_values=3-7,9`                |
| Several attributes    | `/shop?attribute_values=3-7&attribute_values=5-2`       |
| Product tags          | `/shop?tags=<tag-slug>,<tag-slug>`                      |
| Combined              | `/shop/category/kurtis-2?attribute_values=3-7&order=list_price+asc` |

Valid `order` values (anything else errors):
`website_sequence asc`, `publish_date desc`, `name asc`, `list_price asc`,
`list_price desc`.

Notes:

* The `-<id>` suffix on a category slug is required — that is the record id.
  The easiest way to get a correct URL is to apply the filter on `/shop`
  yourself and copy the address bar.
* Tag filtering only works while **Website ▸ Configuration ▸ Settings ▸
  Product Tags filter** is enabled.
* `/shop` requires a signed-in, approved customer on this site, so the tiles
  send anonymous visitors to the login page. That is the B2B gate working, not
  a broken link.

---

## Blocks in this module

| Block                       | What it is                                             |
| --------------------------- | ------------------------------------------------------ |
| Textile Hero Carousel       | Full-bleed Bootstrap carousel, 3 slides                 |
| Textile Trust Strip         | Four icon + label reassurance items                     |
| Textile Category Grid       | 2 columns on a phone, 6 on a desktop                    |
| Textile Offer Banner        | Bulk-discount promo card                                |
| Textile Fabric Rail         | Swipeable circular fabric shortcuts                     |
| Textile Collection Rail     | Swipeable wide collection cards                         |
| Textile Business Features   | Four B2B selling points                                 |
| Textile How It Works        | Four numbered steps with a connector                    |

Plus two **Product Carousels** (the stock `website_sale` Products block,
pre-wired to the *Newest Products* and *Recently Sold Products* filters). They
render through the normal product-card pipeline, so customer-type pricing and
agent price-hiding keep applying — and while a filter returns nothing, the whole
row hides itself instead of showing an empty shelf.

---

## Resetting the page

**Website ▸ Configuration ▸ Reset Homepage Layout** rewrites the homepage from
`views/homepage_layout.xml`. This **discards every edit** made in the builder,
so it is a "start again from the shipped design" button, not a refresh.

---

## Images

`static/src/img/` holds the placeholder photography. They are stand-ins for real
catalogue shots — replace them from the builder (*Replace media*), which stores
the new image as an attachment and leaves these files untouched.
