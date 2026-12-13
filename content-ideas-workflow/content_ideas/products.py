"""The store's product catalogue, read from Shopify's public products feed.

GET {website}/products.json?limit=250&page=N needs no API key and returns each product's
title, handle, body_html, product_type, tags, images[{src}] and variants[{price}].
The product page is {website}/products/{handle}.

Copy generation shows Claude the prints that best match each idea; Claude names the ones a
post features, and their real photos are used for carousel slides and single images.
The catalogue is cached in data/products.json; if the store can't be reached the cache is
used, and with no cache the machine carries on without products.
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
from dataclasses import asdict, dataclass, field
from typing import Any

from .config import Settings
from .net import check, session

log = logging.getLogger(__name__)

PAGE_SIZE = 250
_TAG = re.compile(r"<[^>]+>")
_WORD = re.compile(r"[a-z0-9]+")
_STOP = {"the", "and", "for", "with", "from", "this", "that", "print", "poster", "prints", "posters", "art",
         "car", "cars", "new", "your", "our", "you", "are", "was", "has", "its", "into", "of", "a", "an", "in",
         "on", "to", "is", "it", "at", "by", "or", "as", "be"}


@dataclass
class Product:
    handle: str
    title: str
    url: str
    product_type: str = ""
    tags: list[str] = field(default_factory=list)
    price: str = ""
    images: list[str] = field(default_factory=list)
    summary: str = ""

    def prompt_line(self) -> str:
        bits = [self.handle, self.title]
        if self.product_type:
            bits.append(self.product_type)
        if self.price:
            bits.append(f"from £{self.price}")
        if self.tags:
            bits.append("tags: " + ", ".join(self.tags[:8]))
        if self.summary:
            bits.append(self.summary[:140])
        return " | ".join(bits)

    def words(self) -> set[str]:
        text = " ".join([self.title, self.product_type, " ".join(self.tags), self.summary, self.handle.replace("-", " ")])
        return {w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1}


def _plain(body_html: str | None) -> str:
    return re.sub(r"\s+", " ", html.unescape(_TAG.sub(" ", body_html or ""))).strip()


def normalise(raw: dict[str, Any], website: str) -> Product | None:
    handle = raw.get("handle")
    if not handle or not raw.get("title"):
        return None
    tags = raw.get("tags") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    prices = []
    for v in raw.get("variants") or []:
        try:
            prices.append(float(v.get("price")))
        except (TypeError, ValueError):
            pass
    return Product(
        handle=handle,
        title=str(raw["title"]).strip(),
        url=f"{website.rstrip('/')}/products/{handle}",
        product_type=str(raw.get("product_type") or ""),
        tags=list(tags),
        price=f"{min(prices):.2f}" if prices else "",
        images=[i["src"] for i in raw.get("images") or [] if i.get("src")],
        summary=_plain(raw.get("body_html"))[:300],
    )


def feed_url(settings: Settings) -> str:
    cfg = settings.section("products")
    return cfg.get("feed_url") or f"{settings.business.get('website', '').rstrip('/')}/products.json"


def fetch(settings: Settings) -> list[Product]:
    cfg = settings.section("products")
    url, limit = feed_url(settings), int(cfg.get("max_products", 250))
    website = settings.business.get("website", "")
    http = session()
    products: list[Product] = []
    page = 1
    while len(products) < limit:
        data = check("Shopify", http.get(url, params={"limit": PAGE_SIZE, "page": page}, timeout=30))
        batch = data.get("products") or []
        products += [p for p in (normalise(r, website) for r in batch) if p and p.images]
        if len(batch) < PAGE_SIZE:
            break
        page += 1
    return products[:limit]


def cache_path(settings: Settings):
    return settings.path("data/products.json")


def load(settings: Settings, *, refresh: bool = False) -> list[Product]:
    """Cached catalogue; refetched when older than cache_hours (or refresh=True)."""
    cfg = settings.section("products")
    if not cfg.get("enabled", True):
        return []
    path = cache_path(settings)
    cached: list[Product] = []
    age_hours = float("inf")
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            cached = [Product(**p) for p in data.get("products", [])]
            age_hours = (time.time() - float(data.get("fetched_at", 0))) / 3600
        except (ValueError, TypeError) as exc:
            log.warning("Ignoring unreadable product cache: %s", exc)
    if cached and not refresh and age_hours < float(cfg.get("cache_hours", 12)):
        return cached
    try:
        products = fetch(settings)
    except Exception as exc:
        log.warning("Couldn't read the product feed (%s); %s", exc,
                    "using the cached catalogue" if cached else "carrying on without products")
        return cached
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"fetched_at": time.time(), "products": [asdict(p) for p in products]},
                               ensure_ascii=False), encoding="utf-8")
    log.info("Product catalogue: %d products from %s", len(products), feed_url(settings))
    return products


def shortlist(products: list[Product], text: str, limit: int) -> list[Product]:
    """The products closest to an idea (shared words), then the rest in store order."""
    words = {w for w in _WORD.findall(text.lower()) if w not in _STOP and len(w) > 1}
    ranked = sorted(enumerate(products), key=lambda ip: (-len(words & ip[1].words()), ip[0]))
    return [p for _, p in ranked[:limit]]


def by_handle(products: list[Product]) -> dict[str, Product]:
    return {p.handle: p for p in products}
