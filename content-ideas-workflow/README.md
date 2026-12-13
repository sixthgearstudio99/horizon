# Sixth Gear Studios: AI Content Machine

An automated pipeline that finds what's trending in commercial video production, scores it for
Sixth Gear Studios, writes platform-ready posts, renders images and carousels, publishes approved
posts to Instagram, LinkedIn and YouTube, and feeds real post performance back into scoring.

```
 STAGE 1  Ingest                 STAGE 2  Score                  STAGE 3  Create
┌────────────────────────┐      ┌─────────────────────────┐     ┌───────────────────────────────┐
│ YouTube   (Apify)      │      │ thresholds (≥2k views…) │     │ Claude: hooks, captions,      │
│ LinkedIn  (Apify)      │─────▶│ Claude: virality,       │────▶│ hashtags, carousel slides,    │
│ News      (Tavily)     │      │ relevance, topic        │     │ Reel/Short scripts            │
│ Trends    (Perplexity) │      │ + performance boost ◀─┐ │     │ Kie.ai: images + slides       │
└────────────────────────┘      │ → Airtable Daily Trends│ │     │ → Airtable Content Queue      │
                                └────────────────────────┼─┘     └──────────────┬────────────────┘
                                                         │   human: Status = Approved
 STAGE 5  Learn                                          │                      ▼
┌───────────────────────────────┐                        │     ┌───────────────────────────────┐
│ Apify Instagram scraper       │  performance_profile   │     │ STAGE 4  Publish              │
│ → Airtable Analytics          │────────────────────────┘     │ Blotato → Instagram, LinkedIn,│
│ → topic/format engagement idx │◀─────── published posts ─────│ YouTube  + weekly HTML digest │
└───────────────────────────────┘                              └───────────────────────────────┘
```

Every stage can be run from the CLI, a Claude Code slash command, cron or GitHub Actions, or the
webhook server (n8n, Airtable automations, Make, Zapier).

## Contents

| Path | Purpose |
|---|---|
| `config.toml` | Business profile, keywords, hashtags, topics, thresholds, models, formats and stage switches. Edit this, not the code. |
| `.env.example` | Every API key and account ID. Copy it to `.env`. |
| `content_ideas/sources/` | Stage 1: `youtube.py`, `linkedin.py` (Apify), `tavily.py`, `perplexity.py` |
| `content_ideas/scoring.py`, `feedback.py` | Stage 2: thresholds, Claude scoring, performance boost |
| `content_ideas/storage.py`, `airtable.py` | SQLite history and the Airtable client (upserts, paging, rate limiting) |
| `content_ideas/generation.py`, `media.py` | Stage 3: Claude copy packages and Kie.ai image tasks |
| `content_ideas/publishing.py` | Stage 4: Blotato upload, publish/schedule, status sync |
| `content_ideas/synthesis.py`, `report.py`, `templates/` | Stage 4: weekly digest (HTML + text email) |
| `content_ideas/analytics.py` | Stage 5: Instagram metrics → Analytics → performance profile |
| `content_ideas/server.py` | FastAPI webhook server |
| `content_ideas/pipeline.py`, `cli.py` | Stage orchestration and CLI |
| `run.sh`, `Dockerfile`, `scheduling/` | Running and scheduling |
| `tests/` | 21 offline tests with fake versions of every external service |

## 1. Setup

Requires Python 3.11+.

```bash
cd content-ideas-workflow
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env            # fill in keys (table below)
pytest -q                       # offline check, no keys needed
python -m content_ideas accounts   # lists Blotato account IDs → put them in .env
```

### Keys

| Variable | Used by | Where |
|---|---|---|
| `APIFY_API_TOKEN` | YouTube, LinkedIn, Instagram scrapers | console.apify.com → Settings → Integrations |
| `TAVILY_API_KEY` (`TAVLY_API_KEY` also accepted) | Daily news search | app.tavily.com |
| `PERPLEXITY_API_KEY` | Trend summaries | perplexity.ai → Settings → API |
| `ANTHROPIC_API_KEY` | Scoring, copy, digest (or run `ant auth login` once instead) | platform.claude.com |
| `KEY_AI_API_KEY` (`KIE_API_KEY` also accepted) | Image and carousel generation (Kie.ai) | kie.ai/api-key |
| `BLOTATO_API_KEY` + `BLOTATO_*_ACCOUNT_ID` | Publishing | Blotato → Settings → API; IDs from `accounts` |
| `AIRTABLE_API_KEY`, `AIRTABLE_BASE_ID` | All three tables | airtable.com/create/tokens (`data.records:read`, `data.records:write`) |
| `INSTAGRAM_USERNAME` | Analytics | Your handle |
| `SMTP_*`, `REPORT_FROM`, `REPORT_TO` | Digest email | Mail provider (Gmail: App Password) |
| `WEBHOOK_SECRET` | Webhook server auth | Generate a long random string |

`OPENAI_API_KEY` is listed in `.env.example` as requested but isn't used: Claude is the LLM for
every stage.

### Airtable base

Create one base with three tables. Field names must match exactly. `typecast` is on, so missing
single-select options are created automatically.

**Daily Trends** (Stage 2 writes here, you approve here)

| Field | Type | Notes |
|---|---|---|
| Title | Single line text | primary field |
| Status | Single select | `New`, `Approved`, `Rejected`, `Generating`, `Generated`, `Error` |
| Score | Number | combined Virality & Relevance Score, 1–10 |
| Virality Score, Relevance Score | Number | components |
| Performance Boost | Number (decimal) | from analytics feedback, −1 to +1 |
| Topic | Single select | labels from `config.toml` `[scoring] topics` |
| Platform | Single select | YouTube, YouTube Shorts, LinkedIn, Web |
| Date | Date | |
| Source URL | URL | upsert key |
| Thumbnail | Attachment | or URL; set `airtable_thumbnail_field_type = "url"` |
| Key Summary, Content Angle, Error | Long text | |
| Author | Single line text | |
| Views, Engagement | Number | |

**Content Queue** (Stage 3 writes here; you review, edit and approve here)

| Field | Type | Notes |
|---|---|---|
| Name | Single line text | primary |
| Status | Single select | `Draft`, `Rendering`, `Media Ready`, `Needs Video`, `Approved`, `Publishing`, `Scheduled`, `Published`, `Failed` |
| Format | Single select | `instagram_carousel`, `instagram_single`, `instagram_reel`, `linkedin_post`, `youtube_short` |
| Platform, Topic | Single select | |
| Hook, Caption, Hashtags, Call To Action, Angle | Long text | edit freely before approving |
| Slides, Image Prompt, Image Prompts Used, Video Script, Video Prompt | Long text | |
| YouTube Title | Single line text | |
| Media | Attachment | rendered images (Airtable keeps copies) |
| Media URLs | Long text | one URL per line |
| Video URL | URL | **you** add the edited Reel/Short here |
| Scheduled Time | Date with time (GMT) | optional; empty = next free Blotato slot |
| Blotato Submission ID, Post URL, Error | Text / URL / Long text | |
| Trend Title, Trend Source URL, Trend Record ID | Text | link back to the trend |

**Analytics** (Stage 5 writes here)

| Field | Type |
|---|---|
| Post URL | URL (primary is fine as text) |
| Shortcode, Caption, Content Record ID | Text |
| Format, Topic, Source | Single select (`Source`: Content Machine / Organic) |
| Published At | Date with time |
| Likes, Comments, Shares, Views, Engagement | Number |
| Engagement Index | Number (decimal): 1.0 = average for that format |

To see your top-performing topics, add a view to Analytics grouped by **Topic** and showing the
average **Engagement Index**.

## 2. How it works

### Stage 1: Ingestion (`daily`)
* **YouTube** (`streamers/youtube-scraper`) and **LinkedIn** (`harvestapi/linkedin-post-search` and
  `…/linkedin-profile-posts`) run as Apify actors on your keywords, hashtags and watched profiles.
* **Tavily** runs each `[tavily] queries` entry as a `news` search over the last `day`.
* **Perplexity** (`sonar-pro`) returns a structured JSON list of the day's biggest stories.
* Raw results are saved to `output/raw-DATE.json`. If one source fails, the run continues without it.

### Stage 2: Scoring (`daily`, continued)
1. **Hard filters:** YouTube needs at least 2,000 views and LinkedIn at least 50 engagements. URLs
   seen in earlier runs are skipped.
2. **Claude** scores items in batches. Each item gets virality (1–10, based on momentum such as views
   per day and engagement rate), relevance (1–10, fit with Sixth Gear's positioning) and a topic from
   your fixed list. Claude's prompt also includes your account's own performance history.
3. **Score** = 0.4 × virality + 0.6 × relevance + performance boost, clamped to 1–10.
4. Items that meet `min_relevance` are upserted to **Daily Trends** with Status `New`. If you set
   `auto_approve_min_score`, items at or above it get `Approved` instead. Re-syncing never
   overwrites a Status you've set.

### Stage 3: Creation (`create-posts`, then `generate-media`)
* **`create-posts`** picks up `Approved` trends, highest score first. It marks each one `Generating`
  so parallel runs skip it. Claude then writes one post per format: hook, caption, hashtags (always
  including #VideoProduction, #Filmmaking and #CreativeAgency), CTA, 7 carousel slides with image
  prompts, single-image prompts, and 30-second Reel/Short scripts with timestamps, voiceover,
  on-screen text, a shot list and an AI b-roll prompt. Each post becomes a `Draft` in Content Queue.
* **`generate-media`** sends every image to Kie.ai (`POST /jobs/createTask`, default model
  `nano-banana-pro`, 4:5 at 2K). Carousel slides render their headline as typography. It then polls
  `GET /jobs/recordInfo` until each task succeeds, fails or times out. Results are stored as
  attachments, so the links outlive Kie's temporary URLs.
  * When everything renders, the record moves to `Media Ready` (or straight to `Approved` if
    `auto_publish = true`).
  * If any slide fails, the record is set to `Failed` and the reason is written to Error.
  * Reels and Shorts move to `Needs Video`: the studio shoots the script, then pastes the edited
    video's URL into **Video URL**.

### Stage 4: Publishing and digest (`publish`, `digest`)
* **`publish`** sends `Approved` records to Blotato:
  1. Marks the record `Publishing` first, so an overlapping run can't double-post.
  2. Uploads each media file (`POST /v2/media`).
  3. Creates the post (`POST /v2/posts`). It goes out at **Scheduled Time** if set, otherwise in
     Blotato's next free slot. Instagram infers single image vs carousel from the number of media
     files, and Reels are sent with `mediaType: reel`.
  4. Each run also checks `Scheduled` posts and moves them to `Published` (with Post URL) or `Failed`.
* Nothing publishes without `Status = Approved`, unless you turn on `auto_publish`.
* **`digest`** reads the last 7 days of stored trends and has Claude write the headline, YouTube and
  LinkedIn insights, and 5 ready-to-produce concepts. It saves the report to
  `output/content-ideas-DATE.html` and `.txt` and emails it. The digest also has a "What's working
  on our Instagram" section built from Stage 5 data.

### Stage 5: Analytics feedback (`analytics`)
1. Apify `apify/instagram-scraper` collects your last 90 days of posts: likes, comments, plays, and
   shares where the scraper exposes them (Instagram often doesn't).
2. Posts are matched to Content Queue records by shortcode, which gives their topic and format.
   Organic posts are labelled with a topic by Claude.
3. Each post's **Engagement Index** is its engagement divided by the median for its format. Each
   topic's index is the average over its posts.
4. Metrics go to SQLite and the **Analytics** table, and `data/performance_profile.json` is rebuilt.
5. On the next `daily`, topics with 3 or more posts get a score boost of −1 to +1, and Claude sees
   the history in its scoring prompt. Topics that perform well for your audience then rise to the
   top of Daily Trends.

## 3. Running

```bash
./run.sh daily                         # Stage 1-2
./run.sh daily --ingest-only           # scrape only, no Claude cost (check output/raw-*.json)
./run.sh daily --from-raw output/raw-2026-12-14.json   # re-score without re-scraping
./run.sh daily --sources youtube,tavily
./run.sh create-posts                  # Stage 3 copy for all Approved trends
./run.sh create-posts --trend recXXXX --formats instagram_carousel,linkedin_post
./run.sh generate-media                # Stage 3 images for Draft posts
./run.sh publish                       # Stage 4
./run.sh publish --record recXXXX
./run.sh digest --no-email             # Stage 4 digest
./run.sh analytics                     # Stage 5
./run.sh serve --port 8080             # webhook server
```

Each command prints a JSON summary. Exit codes: `0` ok, `2` finished but some records failed (see
the Error field or the log), `3` nothing to do, `1` failed. Logs are written to the console and to
`output/logs/content_machine.log` (JSON lines, rotated). Set `LOG_FORMAT=json` for JSON console
output.

## 4. Webhooks

```bash
export WEBHOOK_SECRET=...   # in .env
./run.sh serve              # or: docker build -t content-machine . && docker run --env-file .env -p 8080:8080 -v $PWD/data:/app/data content-machine
```

| Endpoint | Stage | Body (all optional) |
|---|---|---|
| `POST /webhooks/run_daily` | 1–2 | `{"sources": ["youtube","tavily"]}` |
| `POST /webhooks/create_post` | 3 | `{"trend_record_id": "rec…", "formats": [...], "generate_media": true}` |
| `POST /webhooks/generate_media` | 3 | `{"content_record_id": "rec…"}` |
| `POST /webhooks/publish_content` | 4 | `{"content_record_id": "rec…"}` |
| `POST /webhooks/weekly_digest` | 4 | `{"send_email": true}` |
| `POST /webhooks/fetch_analytics` | 5 | `{}` |
| `GET /jobs/{id}`, `GET /jobs`, `GET /health` | | |

* **Auth:** send `X-Webhook-Secret: <secret>` or `Authorization: Bearer <secret>`. The server won't
  start without `WEBHOOK_SECRET`.
* **Async by default:** each call returns `202 {"job_id": …}`; poll `/jobs/{id}`. Add `?wait=true`
  to block for up to 5 minutes.
* **Record IDs:** `recordId` is accepted as an alias for the record id fields, which suits Airtable
  scripts.
* **One queue per stage:** two publish jobs can never run at the same time.

```bash
curl -X POST "$HOST/webhooks/create_post?wait=true" \
  -H "X-Webhook-Secret: $WEBHOOK_SECRET" -H "Content-Type: application/json" \
  -d '{"trend_record_id": "recAbc123"}'
```

**Airtable automations (approval → action):**
1. *Daily Trends: when Status = Approved* → **Run script**:
   `await fetch("https://YOUR_HOST/webhooks/create_post", {method: "POST", headers: {"X-Webhook-Secret": "…", "Content-Type": "application/json"}, body: JSON.stringify({recordId: input.config().recordId})})`
2. *Content Queue: when Status = Approved* → the same call to `/webhooks/publish_content`.

**n8n:** use a *Schedule Trigger* node followed by an *HTTP Request* node (POST, header
`X-Webhook-Secret`) for each endpoint. Use the timings from `scheduling/crontab.example`.

## 5. Scheduling

**Claude Code:** `.claude/commands/content-machine.md` adds a slash command. Open Claude Code at the
repo root and run:

```
/content-machine daily
/content-machine create-posts
/content-machine status
/loop 1d /content-machine daily
```

Cloud scheduled tasks (claude.ai/code) also work. Add the keys as environment secrets and allow
these hosts: `api.apify.com`, `api.tavily.com`, `api.perplexity.ai`, `api.anthropic.com`,
`api.kie.ai`, `backend.blotato.com` and `api.airtable.com`. SQLite and the performance profile don't
persist between fresh cloud sessions, so for ongoing operation prefer one of the options below.

**cron** (always-on Mac, Linux box or VPS): see `scheduling/crontab.example`. It runs daily at 06:17,
creates content every 2 hours, publishes hourly, sends the digest on Mondays and runs analytics
nightly.

**GitHub Actions:** copy `scheduling/github-actions.yml` to `.github/workflows/` and add the
secrets. The same schedule runs on GitHub's servers, `data/` is cached between runs, and you can run
any stage by hand from the Actions tab.

**Docker:** run the webhook server on Railway, Fly.io, Render or a VPS, and let n8n or Airtable
automations call it. Mount a volume at `/app/data`.

## 6. Safety defaults

* Nothing is published without a human setting `Approved` (`auto_publish = false`), and trends
  aren't auto-approved (`auto_approve_min_score = 0`).
* Blotato and Kie.ai POSTs are never retried automatically, so a timeout can't double-post or
  double-bill. Reads and Airtable writes retry with backoff on 429 and 5xx.
* If `publish` fails mid-request (for example, a network timeout), check Blotato before
  re-approving. The request may have gone through.
* Claude requests use server-side refusal fallback, so a declined request is retried on a fallback
  model instead of stopping the run.

## 7. Before going live

Confirmed against official client code: the Blotato endpoints (from the official n8n node), the
Kie.ai `createTask`/`recordInfo` API and the Tavily search API (from its official SDK). None of the
services has been called with real keys yet. Check these on the first runs:

1. **Apify actor inputs and outputs.** Run `--ingest-only` and inspect `output/raw-*.json`.
   Third-party actors change field names over time. Override any input in `config.toml`; the parsers
   accept several field-name variants.
2. **Kie.ai model and pricing.** `nano-banana-pro` costs about $0.09 per image, so a 7-slide carousel
   is about $0.63. Switch to `google/nano-banana` (about $0.02 per image) in `[media]` if cost
   matters more.
3. **Blotato.** Publish one test post to a test account, with a Scheduled Time in the future, before
   approving real content.
4. **Instagram shares** aren't exposed by most scrapers. Engagement then means likes + comments,
   and Shares stays empty.

## 8. Rough monthly running cost (default settings)

| Service | Estimate |
|---|---|
| Apify (daily YouTube + LinkedIn, nightly Instagram) | $20–60 (lower `max_*` to reduce) |
| Tavily (5 advanced searches/day) | ~300 credits |
| Perplexity (1 request/day) | <$5 |
| Claude (daily scoring, copy for ~5 trends/week, weekly digest) | ~$10–30 |
| Kie.ai (5 trends/week × 9 images) | ~$15 on nano-banana-pro |
| Blotato, Airtable | your plan |
