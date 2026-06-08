# CC Textile Theme — Product Setup Guide

Keep data entry simple and the storefront will look great automatically. Follow these
conventions when adding products.

## 0. Activate the look (one time)

The theme ships an **elegant ethnic palette** (deep maroon + gold on cream).

1. Go to **Website → Edit** (top-right).
2. Open the **Theme** tab → **Colors**.
3. Pick **"CC Textile"** (it is the first palette in the list).

All buttons, links and badges then use the brand colours. The mobile bottom navigation
(Home · Shop · Wishlist · Cart · Account) and the account dashboard work with no setup.

## 1. Categories = your navigation

Create your top-level browse categories under **Website → eCommerce → eCommerce Categories**
(`product.public.category`). These drive the header menu and the mobile menu.

Suggested set for kurti/textile:

- Kurta, Kurta Sets
- Bottom, Dupatta
- Co-ords / Cord Set
- Sets, Bundles (already created by the Set Builder)
- New Arrivals, Best Sellers, Sale, Festive

Assign each product to one or more categories (product form → **eCommerce** tab → *Categories*).

## 2. Attributes = variants + filters

Create attributes under **Sales → Products → Attributes**. Keep them few — every extra
attribute multiplies the number of variants.

| Attribute | Display type | Notes |
|-----------|--------------|-------|
| **Color** | **Color**    | Fill the *Color* field (`html_color`) on each value → renders swatches on the product page and tablet picker. |
| **Size**  | **Pills** or **Radio** | Renders S / M / L buttons. |

Use **Fabric** / **Work** as either:
- an **attribute** *only if* it changes the variant or the price, or
- a **public category** or **product tag** if it is only for browsing/filtering
  (preferred — avoids a variant explosion).

## 3. Tags & ribbons = badges and merch filters

- **Product tags** (product form → *Tags*) such as *New Arrival*, *Best Seller*, *Festive*
  power the shop filters.
- **Ribbons** (Website → eCommerce → Ribbons) show a corner label on the tile
  (e.g. "NEW", "SALE").

## 4. Images = the fashion look

- Set a clean **main image** (`image_1920`) — portrait **3:4** works best; the grid crops
  to 3:4 automatically.
- Add **3–5 extra angles** under the product's **eCommerce Media** (the product image
  gallery) — the product-page carousel uses them.
- Use a consistent aspect ratio across products so the grid stays tidy.

## 5. Discounts = the "% OFF" badge

The shop tile shows a strike-through price and a **"% OFF"** badge automatically when the
selling price is lower than the regular price. To get it:

- Set the product's **Sales Price** to the regular (MRP) value, and
- Apply a **pricelist** (or customer-type price) with the discounted price.

The badge and strike-through appear for everyone **except website agents** (their prices stay
hidden, by design).

## 6. Sets & Bundles

Keep using the **Set Builder** to create combo sets and bundles, and attach their media with
the existing **Set Product Media** wizard. The theme styles them like any other product and
preserves the set/bundle attribute selector on the product page.

## 7. Pricing & visibility (no theme work needed)

- **Customer-type pricelists** decide who pays what.
- **Visible Customer Types / States** on the product decide who can see it.
- **Website agents** browse with all prices and add-to-cart hidden.

These already work across the new theme — nothing extra to configure.
