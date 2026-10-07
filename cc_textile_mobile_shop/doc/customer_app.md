# Fabtoryx customer app — how it works

The customer app is the shop half of the Fabtoryx mobile app. A customer opens the app, types the shop's website
address, signs in with their WhatsApp number and a one-time code, and shops the same catalogue the website shows
them — same products, same customer-type prices, same cart, same Order Now approval.

Everything the customer sees on the home screen, and the app's brand and look, is set up in Odoo under
**Website → Configuration → Customer App → App Setup**. It can be set up three ways:

| Way | When to use it |
|---|---|
| **By hand** in App Setup | Small changes: reorder, switch a widget off, change a title. |
| **Quick start from catalogue** button | A good first layout in one click, built only from your products and categories. |
| **Claude** with an API key | Describe what you want ("Diwali sale, highlight bundles, maroon look"); Claude reads the catalogue and sets everything up. See [claude_setup_guide.md](claude_setup_guide.md). |

---

## 1. What protects the catalogue

| Rule | How |
|---|---|
| Sign-in | WhatsApp OTP (same as the website). Staff numbers are refused. One phone per customer by default. |
| Home-state rule | A customer whose company is in a state with a geo fence (Gujarat out of the box) can only sign in and shop from inside that state. GPS is checked at sign-in, on every return to the app and every few minutes. Fake-GPS apps are refused. |
| No screenshots | Screenshots and screen recording are blocked on Android and iOS; attempts are logged under **Security Log**. The app is covered in the app switcher. |
| Images | Product pictures are only served through the customer's session and carry the customer's name and id stamped into the pixels. |

Sessions, blocked sign-ins and screenshot attempts are under **Customer App → App Sessions / Security Log**.

---

## 2. Brand and look

App Setup → **Brand & look** tab, plus the logo and name at the top of the form.

| Setting | What it changes | If empty |
|---|---|---|
| App name | Name in the app header | The company name of the website |
| Logo | Logo in the app header | The company logo; if that is empty too, just the name |
| Tagline | Used by Quick start for the hero line | — |
| Theme preset | Picks the accent colour: Rose, Ink, Indigo, Emerald, Saffron, Plum, Maroon | Rose |
| Accent colour | The one brand colour: buttons, active tab, badges, soft tints behind cards | The preset's colour |
| Card style | Product pictures portrait (3:4) or square | Portrait |
| Corners | Sharp / slightly rounded / rounded, for pictures, cards and banners | Slightly rounded |
| Header | Logo + name / logo only / name only | Logo + name |
| Support WhatsApp | "Chat with us" in the app and the WhatsApp help card | The number in Settings, then the trial contact |

The app stays mostly white with dark text; only the accent colour changes. That keeps it calm and lets the product
photos carry the colour.

**Announcements** tab: short messages shown in a thin strip under the header on the home screen ("Free transport
above ₹10,000"). Several messages rotate every few seconds. *Show from / Show until* let you schedule them.

---

## 3. Home widgets

The **Home screen** tab lists the widgets top to bottom. Drag to reorder, toggle **Active** to hide one without
deleting it, open a widget to change it. The **Status** column says whether it shows and, if not, why (e.g. "Needs a
category", "Hidden: countdown has ended"). The phone preview on the right updates as you save.

Every widget can be limited to some **customer types** (e.g. a "Wholesale bundles" rail only for wholesalers).
Products are always filtered by what each customer may see on the website, so a widget never shows a hidden product.

| Widget | What the customer sees | What you set |
|---|---|---|
| **Hero Banner** | Big picture with headline, line and button at the top of the home screen | Title, subtitle, button label, where it goes, picture (optional) |
| **Banner Carousel** | Swipeable slides, auto-advancing, with dots | Slides: picture and/or title, subtitle, button, link |
| **Single Banner** | One wide banner | Picture (or title for a text banner), link |
| **Text Banner** | A short message on a soft tint with an arrow, e.g. "Free transport over ₹10,000" | Title, subtitle, link |
| **Sale Countdown** | Live DAYS : HRS : MIN : SEC timer; disappears by itself when the time is up | Title, end date/time, picture (optional), link |
| **Category Circles** | Round category pictures, sideways | Nothing (top categories) or chosen items |
| **Story Circles** | Instagram-style ringed circles for collections, festivals, tags | Items with link (or nothing = categories) |
| **Category Grid** | Square category tiles with product counts | Nothing (top categories) or a parent category |
| **Image Tiles** | 2 × 2 tiles, or one large + two small | 2–4 items, each with title and link, picture optional |
| **Product Carousel** | Big product slides (photo, name, price, sizes/colours) that advance on their own every few seconds; pause while touched | Product source, limit |
| **Product Rail** | Sideways product cards, snapping, with a "View all" card | Product source, limit, link for View all |
| **Product Grid** | Product cards in 2 columns (3 on big screens) | Product source, limit |
| **Product Tabs** | One block with tabs (New / Best sellers / On offer…) the customer switches between | 2–4 tabs, each with its own product source |
| **Bundle Spotlight** | Rail of bundles showing pieces and price per piece | Nothing (all bundles) or hand-picked |
| **Featured Product** | One product, large, with price and button | The product, a line about it |
| **Recently Viewed** | The last products this customer opened on this phone | Nothing |
| **Shop by Price** | "Under ₹499" style tiles | Price points |
| **Promises / Why Us** | 2–4 icons with short lines ("Pan-India transport") | Items: icon + title |
| **Testimonials** | Swipeable quote cards with stars | Items: name, shop/city, quote, rating |
| **WhatsApp Help Card** | "Need help ordering? Chat with us" | Uses the support WhatsApp number |

**Product sources:** Newest · Best sellers (last 90 days) · On offer (customer's pricelist shows a discount) ·
Bundles · Product tag · Category · Hand-picked products · Website dynamic filter.

**Where a tap goes** (banners, tiles, "View all"): all products · a category · a product tag · a search · a price
range · one product · all bundles.

**Icons for promises:** truck, tag, rupee, shield, refresh (returns), star, chat, box, clock, award, sparkles,
layers (bundles).

---

## 4. Where every image comes from

Nothing in the app shows an empty grey box. Every picture follows a chain and stops at the first one it finds.

| Where | 1st | 2nd | 3rd | Last resort |
|---|---|---|---|---|
| **Header logo** | App Setup logo | Company logo (Settings → Companies) | — | Shop name as text |
| **Hero / Single banner / Countdown** | Picture uploaded on the widget | "Picture from product" chosen on the widget | Photo of a product matching where the widget links (that category / tag / product / bundles) | Hero: newest product photo. Then a clean **text card** on a soft accent tint |
| **Carousel slide / Image tile / Story** | Picture uploaded on the item | "Picture from product" on the item | Photo matching the item's link: category picture (else a product photo from it), tag / bundles / price range / search → a product photo from those, all products → newest product | Text slide / tinted tile with the title |
| **Category circle / grid tile** | The website category's image (Website → eCommerce → Categories) | Newest product photo from that category | — | Tinted placeholder with the first letter |
| **Product carousel slide** | Product image (as product card) | | | Placeholder |
| **Product card / product page** | Product image | Extra product images | Variant image | Tinted placeholder with the first letter |
| **Featured product** | Picture uploaded on the widget | The product's image | — | Placeholder |
| **Testimonial / promise** | Icons and text only | | | |

Rules that always hold:

- **Every picture carries the customer watermark, following the website setting** (Website → Settings → Textile
  Website Watermark → *Watermark Mode*, *Opacity*):
  - **CSS Style (faster, default)** — the app gets the normal, cached picture and paints a see-through tiled label
    over product pictures, the same label as the website: `#<customer id>-<design number>` (e.g. `#42-5046`; a
    product without a design number shows `#42 · name`) — on product lists, search, the product page, bag and
    orders; not on the home screen. Nothing is re-rendered on the server, so pictures load as fast as plain images.
  - **Image (baked in)** — the server draws the customer's name + id into the pixels of every picture (heavier; only
    worth it if the picture *file* itself must carry the mark).
  Screenshots and screen recording are blocked in the app either way; the shop logo is never marked.
- When a banner borrows a product photo ("Picture from product", or a fallback), it is fetched through the same
  watermarked route — never copied into the banner.
- Pictures are only ever loaded by a signed-in customer; there is no public URL to share.
- Upload banners at least 1200 px wide; hero pictures look best portrait-ish (about 1:1), carousel slides wide
  (about 16:9), tiles about 5:4.

---

## 5. The app's screens

- **Bottom tab bar** — Home, Categories, Wishlist, Bag, Profile — stays on every screen (product list, product page,
  orders, business details, search). It hides only during checkout and the order-placed screen, and while typing on
  Android. Tapping the current tab again scrolls Home back to the top.
- **Product cards** show what else a design comes in: size chips (XL · XXL) from your design families, or colour
  dots from variant colours — only options the customer may see.
- **Product page** of a bundle lists what's inside as colour pills (dot, name, pieces), grouped by size, with the price
  per piece; the quantity stepper shows the total pieces. Colours without a swatch in Odoo get a dot from the colour
  name (navy blue, rama, gajri, mehendi…).
- **Header** on every screen: back (or the brand on Home), then search, wishlist and bag with counts.
- **Fast home screen**: one request brings every widget; the list only builds widgets near the screen and product
  rails only their first cards, so pictures download as the customer scrolls — each picture once. There is no
  watermark on the home screen (product lists, search, the product page, bag and orders keep it).
- **Back**: iOS swipe from the edge, Android back button. From a tab other than Home, back goes to Home; from Home it
  leaves the app. Sort and filter sheets close first.
- Works from small (320 px) to large phones and tablets: grids go to 3 columns on wide screens, pictures keep their
  shape, text sizes are capped so large system fonts don't break the layout.
- Text fields have no blue focus ring or underline; the border just darkens while typing.

---

## 6. Setting it up by hand — a sensible order

1. App Setup → set the logo (or check the company logo), name, accent colour.
2. Press **Quick start from catalogue** for a first layout.
3. Upload a hero picture (or pick "Picture from product"), adjust its title and button.
4. Add an announcement.
5. Check **Status** says "Shows" everywhere; fix anything flagged.
6. Open the app and pull down on Home to refresh.

## 7. For developers

- Odoo: `cc_textile_mobile_shop` — models `cc.textile.mobile.app` (brand, look, config API), `cc.textile.mobile.section`
  / `.section.item` (widgets), `cc.textile.mobile.announcement`. API under `/fabtoryx/shop/v1/`; the home payload is
  built in `controllers/shop.py` (`_home_block`, `_picture`, `_category_image`).
- App: `Fabtoryx/frontend` — `src/shop/HomeBlocks.tsx` dispatches to `src/shop/widgets/*`; `src/shop/TabBar.tsx` is
  the persistent tab bar; `src/shop/ui.tsx` has the header, placeholder and input.
- Adding a widget type: add it to `SECTION_TYPES` and `WIDGET_RULES` (Odoo), build its payload in `_home_block`, add a
  component and a case in `HomeBlocks.tsx`, add a fixture in `__tests__/shop/HomeBlocks.test.tsx`, and describe it here
  and in the Claude guide. An older app ignores widget types it doesn't know.
- Tests: `odoo-bin … --test-tags /cc_textile_mobile_shop` and `npm test` in `Fabtoryx/frontend`.
