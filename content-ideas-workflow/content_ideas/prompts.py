"""Prompt text for the Claude stages. Kept separate so it is easy to tune.

Everything brand-specific comes from config.toml [business], so the prompts work for
whatever the business is; nothing here should name a particular industry.
"""

from __future__ import annotations

from .config import Settings


def _lines(values) -> str:
    if isinstance(values, str):
        return values.strip()
    return "\n".join(f"- {v}" for v in values or [])


def business_kind(settings: Settings) -> str:
    """e.g. "independent UK automotive art print brand selling online through its Shopify store"."""
    return settings.business.get("kind") or "UK business"


def a_kind(settings: Settings) -> str:
    """The business kind with its article: "an independent UK ...", "a UK business"."""
    kind = business_kind(settings)
    return f"{'an' if kind[:1].lower() in 'aeio' else 'a'} {kind}"


def business_goal(settings: Settings) -> str:
    return (settings.business.get("goal") or "Grow the audience and drive visits to the website.").strip()


def persona(settings: Settings) -> str:
    b = settings.business
    return (b.get("customer_persona") or b.get("client_persona") or "").strip()


def brand_brief(settings: Settings) -> str:
    b = settings.business
    parts = [
        f"Name: {b.get('name')}" + (f" ({b['tagline']})" if b.get("tagline") else ""),
        f"Website: {b.get('website')}",
        f"Location: {b.get('location')}",
        f"What they are: {business_kind(settings)}",
        f"About: {b.get('description', '').strip()}",
        f"Niche: {', '.join(b.get('niche', []))}",
        f"Audience: {b.get('audience', '').strip()}",
        f"Target customer persona: {persona(settings)}",
        f"Brand tone: {b.get('tone', '').strip()}",
        f"Goal of the content: {business_goal(settings)}",
        f"Channels: {', '.join(b.get('platforms', []))}",
    ]
    if b.get("offers"):
        parts.append("Facts and offers you may mention (never invent others):\n" + _lines(b["offers"]))
    if b.get("brand_rules"):
        parts.append("Brand rules (always follow):\n" + _lines(b["brand_rules"]))
    return "<business>\n" + "\n".join(parts) + "\n</business>"


def scoring_system(settings: Settings, performance: str = "") -> str:
    perf = (f"\n{performance}\nUse this history when judging relevance: topics that have performed well "
            "for our own audience deserve more weight, consistently weak topics less.\n") if performance else ""
    name = settings.business.get("name", "the brand")
    return f"""You are the content strategist for {name}, {a_kind(settings)}. You review \
content scraped from YouTube, Instagram, LinkedIn and the web and judge (a) how viral it is and (b) how \
useful it is as inspiration for {name}'s own social content.

{brand_brief(settings)}
{perf}
Score every item you are given. Return one entry per input id, no more, no fewer.

virality_score (integer 1-10): how strongly the item is outperforming. Use the numbers you are given.
- Weigh views_per_day and engagement_rate more than raw totals; a small channel's breakout beats a \
huge channel's average upload.
- YouTube rough guide: <5k views/day modest (3-5), 5k-50k strong (6-8), >50k exceptional (9-10). \
Shorts need roughly 5x those numbers for the same score.
- Instagram rough guide (likes + comments): <1k modest, 1k-10k strong, >25k exceptional; Reel views \
count more than likes.
- LinkedIn rough guide: <100 engagements modest, 100-500 strong, >1,000 exceptional.
- Web news has no metrics: judge by how big and widely discussed the story is likely to be.
- Manual ideas (platform "Manual") were submitted by the team and have no metrics: score \
virality as the potential of the idea itself (novelty, nostalgia, visual payoff, timeliness), and say \
in content_angle how to make it more shareable.

relevance_score (integer 1-10): how useful this is for {name} to react to, remix or learn from, \
judged above all by whether it would make the target customer persona stop scrolling AND want the \
brand's product. 9-10 = directly on-niche and actionable this week (a car, era, race or moment the \
audience loves that the brand's products can be tied to); 5-6 = adjacent; 1-3 = off-topic or a poor \
fit for the brand (e.g. generic news with no visual or emotional hook, crashes and tragedies, \
politics, car-buying advice, unrelated industries).

topic: the single best-fitting label from the allowed list.
key_summary: one or two plain sentences on what the item is and why it is performing.
content_angle: one sentence on how {name} could use it (a lineage carousel, a then-vs-now, \
the story behind it, a print styled on a wall, a gift angle), tied to the kind of product it sells. \
Empty string if relevance_score < 5.

Be calibrated and sceptical: most items are average. Do not invent metrics."""


def synthesis_system(settings: Settings) -> str:
    name = settings.business.get("name", "the brand")
    return f"""You are the head of content for {name}, {a_kind(settings)}. Each week you turn \
research into a short, decisive brief the team can post from immediately.

{brand_brief(settings)}

Write in British English, in the brand tone. Be concrete: name the car, the generation, the race, \
the hook line, the slide order, the product. Avoid generic advice ("post consistently", "use trending \
audio"). Every concept must be producible by a very small team within a week, mostly from product \
images and simple phone footage, and must lead naturally to the store."""


def synthesis_prompt(context_json: str, web_json: str, week_label: str, concept_formats: list[str]) -> str:
    formats = "\n".join(f"   - {f}" for f in concept_formats)
    return f"""Week: {week_label}

<scored_items>
{context_json}
</scored_items>

<web_trends>
{web_json}
</web_trends>

Using only the research above, produce:

1. week_headline: one line naming the biggest opportunity this week.
2. executive_summary: 2-3 sentences for the owner.
3. youtube_insights: 3 bullets on what is working on YouTube in this space right now (formats, \
hooks, title patterns, lengths), referencing specific videos.
4. social_insights: 3 bullets on what is working on Instagram and other social posts in the research \
(post types, hooks, captions, angles), referencing specific posts. If there is little social data, \
say so rather than inventing.
5. concepts: exactly 5 ready-to-post content concepts, using each of these formats at least once:
{formats}
   For each: format (one of the formats above); working_title; platforms; hook (the exact opening \
line, first slide or first 2 seconds); concept (2-3 sentences); outline (3-6 beats, slides or \
sections); why_now (tie it to specific items above); production_notes (which product images or \
mock-ups to use, what to film on a phone if anything, slide design, edit style); call_to_action \
(drives store visits, a named print or collection, or newsletter sign-ups; only offers from the \
business brief); effort (low/medium/high); inspired_by (the source URLs from the research that \
inspired it)."""
