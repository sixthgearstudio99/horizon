# SixthGear Studios: design notes (December 2026)

Read this with `CLAUDE.md`, which wins on any clash.

**Job of the design:** a gift buyer or a car owner should see what is sold, what it costs and how to
buy it without leaving the page they are on. The prints are the only decoration.

## Colour
| Use | Colour |
|---|---|
| Pages, header, cart | Graphite `#141416`; raised panels `#212125` |
| Text on Graphite, light sections (shelf, sizes, reviews) | Bone `#F1EEE9` |
| Announcement bar and Add to cart only | Vermilion `#E8392B`, white bold 19px+ |

Never Vermilion for prices, "Quick add", "Shop" buttons or links. Those are Bone.

## Type
Headings: Archivo ExtraBold, slightly expanded, sentence case (`assets/sgs-archivo-800.woff2`, 14KB).
Everything else: Inter. Nothing smaller than 13px.

## Shape
Liquid glass (`assets/sgs-glass.css`, on while Theme settings > SixthGear: glass look is ticked):
pill buttons, 26px cards, large rounded panels with a lit rim. Untick it for the flat look: corners
8px on buttons, 10px on cards and photos.

- The glass is clear, not frosted or white: a very light tint, little blur, and a crisp lit edge.
  What sits behind text is dimmed (brightness), never fogged. The cart and cards on Bone stay solid dark.
- Real blur only on things that float over a photo or the page (header, hero tag, room names, sticky
  bar, quick add). Everything that repeats is painted glass, because blur is slow on phones.
- Prints are never tinted or covered with a sheen.
- The highlight on a Vermilion button stops above its label, so the white text keeps its contrast.
- The light behind dark sections is a tiny blurred copy of the section's own photo, muted.

## Where things live
- `assets/sgs-revamp.css`: the flat look under everything.
  New classes start `rv-`.
- `assets/sgs-glass.css`: the glass on top of it, loaded last.
- `assets/sgs-revamp.js`: quick add, buy forms, tabs, cart suggestions.
- `snippets/sgs-product-card.liquid`: the one product card, used everywhere.
- `sections/sgs-quick-add.liquid` + `snippets/sgs-rv-buy.liquid`: the quick-add sheet.
- `sections/sgs-rv-*.liquid`: homepage sections, all editable in the theme editor.
- `snippets/sgs-cart-addons.liquid`: suggestions in the cart drawer (Theme settings > SixthGear: cart suggestions).

## Words
Prices, discounts and review figures always come from the store. In the announcement bar, `[discount]`
becomes the live discount and disappears when it is switched off.
