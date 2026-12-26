# SixthGear Studios: design notes (December 2026)

Read this with `CLAUDE.md`, which wins on any clash.

**Job of the design:** a gift buyer or a car owner should see what is sold, what it costs and how to
buy it without leaving the page they are on. The prints are the only decoration.

## Colour
| Use | Colour |
|---|---|
| Pages, header, cart | Bottle Green `#0F372B`; raised panels `#164A3A` |
| Text on green, light sections (shelf, sizes, reviews) | Bone `#EFE7DA` |
| Announcement bar and Add to cart only | Vermilion `#E8392B`, white bold 19px+ |

Never Vermilion for prices, "Quick add", "Shop" buttons or links. Those are Bone.

## Type
Headings: Archivo ExtraBold, slightly expanded, sentence case (`assets/sgs-archivo-800.woff2`, 14KB).
Everything else: Inter. Nothing smaller than 13px.

## Shape
Corners 8px on buttons, 10px on cards and photos. No glass, glow or gradients. No text over photos,
except the solid name tag on the hero.

## Where things live
- `assets/sgs-revamp.css`: the whole look, loaded last. New classes start `rv-`.
- `assets/sgs-revamp.js`: quick add, buy forms, tabs, cart suggestions.
- `snippets/sgs-product-card.liquid`: the one product card, used everywhere.
- `sections/sgs-quick-add.liquid` + `snippets/sgs-rv-buy.liquid`: the quick-add sheet.
- `sections/sgs-rv-*.liquid`: homepage sections, all editable in the theme editor.
- `snippets/sgs-cart-addons.liquid`: suggestions in the cart drawer (Theme settings > SixthGear: cart suggestions).

## Words
Prices, discounts and review figures always come from the store. In the announcement bar, `[discount]`
becomes the live discount and disappears when it is switched off.
