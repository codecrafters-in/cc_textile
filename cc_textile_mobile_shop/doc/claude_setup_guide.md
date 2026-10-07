# Claude setup guide — Fabtoryx customer app

You are setting up the home screen, brand and look of the Fabtoryx customer app for a textile shop running Odoo.
Everything is done through three Odoo methods called over Odoo's JSON-2 API with an API key the user gives you.
You never edit files or the database directly.

Read [customer_app.md](customer_app.md) once for what each widget looks like and where pictures come from.

## 0. What you need from the user

- The Odoo URL (e.g. `https://kurti.design`) and, if they have several databases, the database name.
- An Odoo **API key** of a user in the group **Customer App Manager** (website designers/admins have it).
  Created in Odoo: avatar → My Profile → Account Security → New API Key.
- A **brief**: what the shop sells, the season or sale, what to highlight, the look they like, dates.

If something essential is missing (URL, key), ask. If the brief is vague, make sensible choices and say what you chose.

## 1. Calling the API

Every call is a `POST` to `<url>/json/2/cc.textile.mobile.app/<method>`:

```http
POST https://kurti.design/json/2/cc.textile.mobile.app/fabtoryx_catalogue_summary
Authorization: bearer <API_KEY>
X-Odoo-Database: <database>          # only needed when the server has several
Content-Type: application/json

{}
```

Arguments go in the JSON body by name. The reply is the method's return value as JSON. An HTTP 4xx/5xx reply has an
error message — read it and fix the call (403 usually means the key's user is not a Customer App Manager).

| Method | Body | Returns |
|---|---|---|
| `fabtoryx_catalogue_summary` | `{}` | The real catalogue and the current config (see §2) |
| `fabtoryx_export_config` | `{}` | The current config in the same shape you send |
| `fabtoryx_apply_config` | `{"config": {...}, "mode": "replace" \| "append", "dry_run": true \| false}` | `{ok, errors[], warnings[], summary, preview_html}` |

`fabtoryx_apply_config` writes nothing when there is any error, and nothing when `dry_run` is true (the default).
`mode: "replace"` archives the current widgets and announcements (they can be restored in Odoo) and puts yours in
their place; `"append"` adds your widgets after the existing ones. `brand` and `look` are only changed for the keys
you send.

## 2. The playbook

1. **Read the catalogue**: call `fabtoryx_catalogue_summary`. Note:
   - `categories` (id, name, parent_id, product_count, has_image, products_with_image),
   - `tags`, `customer_types`, `attributes` (colours, fabrics, sizes), `price_range`, `bundle_count`,
   - `best_sellers` and `newest` products (id, name, price, has_image, is_bundle),
   - `widgets` (every widget type with what it needs), `icons`, `palette`,
   - `current_config` (what is live now).
2. **Design** the home screen from the brief using only ids from the summary (§4 rules).
3. **Dry run**: call `fabtoryx_apply_config` with `dry_run: true`. Fix every entry in `errors` and call again until
   `ok` is true. Read `warnings` and fix them unless you have a reason not to.
4. **Apply**: call again with `dry_run: false`.
5. **Confirm**: call `fabtoryx_export_config`; every section's `status` should be `"Shows"`. Tell the user what you
   set up, in plain words, and that customers see it after pulling down on Home (or reopening the app).

For a small change ("add a countdown for Diwali ending 5 Nov"), use `mode: "append"` with only the new widget, or
`fabtoryx_export_config` → edit → `replace` to change existing ones.

## 3. The config format

```jsonc
{
  "brand": {                       // all optional
    "app_name": "Patel Fashion House",   // ≤ 40 chars; "" = use the company name
    "tagline": "Wholesale kurtis from Surat", // ≤ 80
    "support_whatsapp": "+919876543210",
    "logo": { "data": "<base64 PNG/JPEG/WebP>" }   // only if the user gave you a logo file
  },
  "look": {                        // all optional
    "theme_preset": "maroon",      // rose | ink | indigo | emerald | saffron | plum | maroon | custom
    "accent_color": "#9F1239",     // optional; set from the preset when omitted
    "card_style": "portrait",      // portrait | square
    "corner_radius": "small",      // none | small | medium
    "header_style": "logo_name"    // logo_name | logo | name
  },
  "announcements": [               // ≤ 5; optional dates in UTC "YYYY-MM-DD HH:MM:SS"
    { "message": "Diwali sale: extra 5% on bundles", "date_end": "2026-11-05 18:29:59" }
  ],
  "sections": [ /* widgets, top to bottom, ≤ 20 — see §4 */ ]
}
```

Every section has `"type"` and usually `"title"` (≤ 60), optional `"subtitle"` (≤ 140), `"cta_label"` (≤ 24),
`"link"`, `"background_color"` (`#RRGGBB`, use sparingly) and `"customer_type_ids"` (ids from the summary; omit =
everyone).

**Links** — where a tap goes:

```jsonc
{ "type": "all" }                         // all products
{ "type": "category", "category_id": 9 }
{ "type": "tag", "tag_id": 1 }
{ "type": "search", "query": "chikankari" }
{ "type": "price", "min_price": 0, "max_price": 499 }
{ "type": "product", "product_id": 42 }
{ "type": "bundles" }                     // all bundles
{ "type": "none" }
```

**Pictures** — `"image"` on picture widgets and on items:

```jsonc
{ "from": "product", "id": 42 }    // that product's photo (watermarked per customer) — preferred
{ "from": "category", "id": 9 }    // that category's own picture
{ "data": "<base64>" }             // a picture the user gave you, ≤ 5 MB, JPEG/PNG/WebP
```

Remote URLs are refused. You cannot generate pictures; when you have none, **leave `image` out** — the app uses a
matching product photo, then a clean text card (see customer_app.md §4). Prefer `{"from": "product"}` with a product
whose `has_image` is true for heroes.

## 4. Widgets

| type | needs | items | notes |
|---|---|---|---|
| `hero` | `title` | — | Top of the screen. `image` optional (product photo is best), `cta_label`, `link`. |
| `banner_carousel` | — | 1–8 | Each item: `title` and/or `image`, `subtitle`, `cta_label`, `link`. |
| `promo_banner` | — | — | One wide banner: `image` (a designed banner) or just `title` + `subtitle` + `link`. |
| `text_banner` | `title` | — | Short message + `subtitle` + `link`, no picture. Great for offers and policies. |
| `countdown` | `title`, `ends_at` | — | `ends_at` UTC in the future. Hides itself afterwards. `image`, `link`, `cta_label` optional. Max one. |
| `category_circles` | — | 0–12 | Omit items to show top categories automatically (recommended). |
| `story_circles` | — | 0–12 | Each item needs `title` + `link` (tags, collections, searches). Omit = categories. |
| `category_grid` | — | — | Square tiles of top categories, or sub-categories of `category_id`. |
| `image_tiles` | — | 2–4 | Each item needs `title` + `link`; `image` optional. `tile_layout`: `grid` or `one_two` (3 items). |
| `product_carousel` | `product_source` | — | Big auto-sliding product slides. Keep `limit` 4–8. Good near the top or mid-page; max one or two. |
| `product_rail` | `product_source` | — | Sideways. `limit` 2–40 (default 12). `link` = "View all". |
| `product_grid` | `product_source` | — | 2–3 columns. Keep `limit` ≤ 8 on the home screen. |
| `product_tabs` | — | 2–4 | Each item: `title` + `product_source` (`newest`, `best_sellers`, `discounted`, `bundles`, `tag`+`link{tag}`, `category`+`link{category}`). |
| `bundle_spotlight` | — | — | Bundles with pieces and price per piece. Source `bundles` (default) or `manual`+`product_ids`. Only if `bundle_count` > 0. |
| `featured_product` | `product_id` | — | One product, large. `subtitle` = a line about it. |
| `recently_viewed` | — | — | Filled on the phone. Put it near the bottom. |
| `price_rail` | `price_points` | — | 1–6 numbers, e.g. `[299, 499, 999]`; pick from `price_range`. |
| `promises` | — | 2–4 | Each item: `icon` (from `icons`) + `title` (2–3 words). |
| `testimonials` | — | 1–8 | Each item: `title` (name), `subtitle` (shop/city), `body` (quote), `rating` 1–5. Only real quotes the user gives you. |
| `whatsapp_cta` | — | — | Needs a support WhatsApp number (brand or Odoo settings). Near the bottom. |

**product_source**: `newest`, `best_sellers`, `discounted`, `bundles`, `tag` (+`tag_id`), `category` (+`category_id`),
`manual` (+`product_ids`).

## 5. Design rules

- **6–10 widgets.** Start with `hero` (or `banner_carousel`), then `category_circles` or `story_circles`.
- Mix kinds: a browsing widget, a product widget, a trust widget, a product widget… avoid three product rails in a row.
- **One accent colour** from `palette` that fits the brief (festive → maroon/saffron, premium → ink/plum, fresh →
  emerald). Don't use `background_color` on more than one or two widgets; keep it a very light tint.
- **Real data only:** ids from the summary; categories with `product_count` > 0; never invent testimonials, prices or
  dates. Skip `bundle_spotlight` when `bundle_count` is 0, `best_sellers` when the list is empty.
- Titles short and concrete ("Festive kurtis", not "Explore our amazing collection"). Sentence case.
- Sales: `countdown` + a matching `announcement` with the same end date; link both to what's on sale.
- Wholesale shops: show bundles and price per piece early; promises like "Wholesale prices", "Pan-India transport".
- Put `recently_viewed` and `whatsapp_cta` near the end.
- Dates are UTC: India 23:59 on 5 Nov = `"2026-11-05 18:29:59"`.

## 6. Example

**Brief:** "Diwali sale until 5 November, push bundles and festive kurtis, maroon look, we're Patel Fashion House in
Surat." With a summary showing categories Kurtis (9), Bundles (2), 3 Piece Suits (10), tag Design of the Day (1),
4 bundles, newest product 42 with a picture:

```json
{
  "config": {
    "brand": { "app_name": "Patel Fashion House", "tagline": "Wholesale festive wear from Surat" },
    "look": { "theme_preset": "maroon", "card_style": "portrait", "corner_radius": "small" },
    "announcements": [{ "message": "Diwali sale: extra 5% on bundles till 5 Nov", "date_end": "2026-11-05 18:29:59" }],
    "sections": [
      { "type": "hero", "title": "The Diwali edit", "subtitle": "Festive kurtis and suits, wholesale prices",
        "cta_label": "Shop festive", "image": { "from": "product", "id": 42 }, "link": { "type": "tag", "tag_id": 1 } },
      { "type": "category_circles", "title": "Shop by category" },
      { "type": "countdown", "title": "Diwali sale ends in", "ends_at": "2026-11-05 18:29:59",
        "cta_label": "Shop the sale", "link": { "type": "bundles" } },
      { "type": "bundle_spotlight", "title": "Bundles & sets", "subtitle": "Better price per piece" },
      { "type": "promises", "items": [
        { "icon": "rupee", "title": "Wholesale prices" }, { "icon": "truck", "title": "Pan-India transport" },
        { "icon": "shield", "title": "Quality checked" }, { "icon": "chat", "title": "WhatsApp support" } ] },
      { "type": "product_tabs", "title": "Trending now", "items": [
        { "title": "New", "product_source": "newest" },
        { "title": "Festive", "product_source": "tag", "link": { "type": "tag", "tag_id": 1 } },
        { "title": "On offer", "product_source": "discounted" } ] },
      { "type": "image_tiles", "title": "Explore", "tile_layout": "grid", "items": [
        { "title": "Kurtis", "link": { "type": "category", "category_id": 9 } },
        { "title": "3 Piece Suits", "link": { "type": "category", "category_id": 10 } },
        { "title": "Bundles", "link": { "type": "bundles" } },
        { "title": "Under ₹499", "link": { "type": "price", "min_price": 0, "max_price": 499 } } ] },
      { "type": "price_rail", "title": "Shop by price", "price_points": [299, 499, 999] },
      { "type": "recently_viewed", "title": "Recently viewed" },
      { "type": "whatsapp_cta", "title": "Need help ordering?", "subtitle": "Chat with us on WhatsApp" }
    ]
  },
  "mode": "replace",
  "dry_run": true
}
```

Then the same body with `"dry_run": false`.

## 7. Common errors and fixes

| Error says | Fix |
|---|---|
| `product N does not exist or is not published` | Use an id from `newest` / `best_sellers`. |
| `category N does not exist` / `tag N does not exist` | Use ids from `categories` / `tags`. |
| `'title' is required` | Add a title (hero, text_banner, countdown need one). |
| `needs 2-4 items` | Item widgets have limits — see §4. |
| `needs a link (where the tile goes)` | Every image tile / story item needs `link`. |
| `ends_at is in the past` | Use a future UTC date. |
| `icon must be one of …` | Use an icon from `icons`. |
| `remote image URLs are not fetched` | Use `{"from": "product", "id": …}` or base64 `data`, or omit the picture. |
| `Only Customer App Managers can change the customer app.` | The API key's user needs the Customer App Manager group. |
