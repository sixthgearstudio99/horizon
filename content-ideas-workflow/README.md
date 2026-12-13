# SixthGear Studios: AI Content Machine

An automated content pipeline for SixthGear Studios, a UK automotive art print brand selling through
its Shopify store (sixthgearstudios.co.uk). It collects car-culture ideas from trend scrapers and from
the team's own Airtable form, and scores them against the target customer persona and the brand
brief in `config.toml` (taken from the website: voice, offers, brand rules, colours). It writes copy
for every channel, builds Reels and TikTok videos automatically (`video.py`, ffmpeg), features and
links the store's real prints (read from the public Shopify product
feed), uses their product photos in carousels and single images, renders the remaining images with
AI in the brand palette, and can build a Notion production blueprint for each idea. Posts go out when an Airtable formula says `POST_NOW`. Finally, it measures real
engagement on Instagram, LinkedIn and X, and feeds the results back into scoring.

> **Setting it up for SixthGear (Instagram + TikTok)? Start with [GETTING_STARTED.md](GETTING_STARTED.md):**
> a plain-English, browser-only guide. This README is the full technical reference.

**Posting modes** (`[publishing] mode`):
* `"manual"` (default, the cheapest): the machine makes every post and stores it in Airtable
  ready to post by hand: images, or the video, in **Media** (files made here are uploaded with
  Airtable's `uploadAttachment` endpoint, 5 MB max, so videos are encoded to fit), a paste-ready
  **Post Text** and **How To Post** steps. `publish` does nothing; Blotato isn't needed. The Sunday
  `analytics` run matches your Instagram posts to their queue records by caption and marks them Published.
* `"blotato"`: formula-driven automatic posting through Blotato, as described in Stage 5 below.

With `[media] ai_images = false` (default) anything without a product photo becomes a free brand
text card (`cards.py`, ffmpeg) instead of a Kie.ai image.

Supported channels: Instagram (Reels, Carousels, Single Images), TikTok (photo slideshows and videos), LinkedIn, YouTube (Shorts and
long-form), Twitter/X, Notion and an email newsletter (the weekly digest). The shipped `config.toml`
posts to **Instagram and TikTok only**, on budget settings, with formats that need no filming
(Instagram carousel, Instagram single image, TikTok photo slideshow). To add another channel, add its format to
`[generation] formats` and set its `BLOTATO_*_ACCOUNT_ID`.

```
 STAGE 1  Hybrid ingestion        STAGE 2  Scoring                 STAGE 3  Copy + Notion blueprint
┌──────────────────────────┐     ┌──────────────────────────┐     ┌────────────────────────────────┐
│ YouTube, LinkedIn (Apify)│     │ ≥2,000 YouTube views     │     │ Claude: IG captions, X threads,│
│ News (Tavily)            │────▶│ Claude: virality +       │────▶│ LinkedIn viral-hook posts,     │
│ Trends (Perplexity JSON) │     │ relevance to the client  │     │ YouTube Short/long outlines    │
│ Team ideas (Airtable     │     │ persona, topic           │     │ Notion: script, shot list,     │
│ form → "Ideas" table)    │     │ + performance boost ◀──┐ │     │ editing guide → URL in Airtable│
└──────────────────────────┘     │ → "Ideas & Trends"     │ │     └───────────────┬────────────────┘
                                 └────────────────────────┼─┘                     ▼
 STAGE 6  Analytics feedback                              │     ┌────────────────────────────────┐
┌──────────────────────────────┐   performance profile    │     │ STAGE 4  Media (Kie.ai)        │
│ Apify: Instagram, LinkedIn, X│──────────────────────────┘     │ high-res images, carousel      │
│ likes, comments, shares,     │                                │ slides, Reel/Short video       │
│ reposts → "Analytics"        │◀──── published posts ──┐       │ prompt scripts                 │
└──────────────────────────────┘                        │       └───────────────┬────────────────┘
                                                        │   human: Status = Approved + Post Date
                                ┌───────────────────────┴───────────────────────▼────────────────┐
                                │ STAGE 5  ready_to_post = POST_NOW → Blotato → Instagram, X,    │
                                │ LinkedIn, YouTube    ·    weekly HTML digest email             │
                                └────────────────────────────────────────────────────────────────┘
```

You can run every stage from the CLI, a Claude Code slash command, cron or GitHub Actions. The
webhook server also exposes every stage, for n8n (a workflow is included), Airtable automations,
Make or Zapier.

## Contents

| Path | Purpose |
|---|---|
| `config.toml` | Brand profile (from the website), **customer persona**, offers, brand rules, keywords, hashtags, hook structures, topics, thresholds, formats and stage switches. Edit this, not the code. |
| `.env.example` | Every API key and account ID. Copy it to `.env`. |
| `content_ideas/sources/` | Stage 1: `youtube.py`, `instagram.py`, `linkedin.py` (Apify), `tavily.py`, `perplexity.py`, `manual.py` (Airtable form ideas) |
| `content_ideas/scoring.py`, `prompts.py`, `feedback.py` | Stage 2: thresholds, persona-based Claude scoring, performance boost |
| `content_ideas/storage.py`, `airtable.py` | SQLite history and the Airtable client (upserts, paging, rate limiting) |
| `content_ideas/generation.py` | Stage 3: multi-platform copy packages |
| `content_ideas/blueprint.py` | Stage 3: Notion Production Blueprints |
| `content_ideas/media.py` | Stage 4: Kie.ai image and carousel tasks |
| `content_ideas/products.py` | The Shopify catalogue (public products feed, cached) that posts feature |
| `content_ideas/video.py` | Builds Reels / TikTok videos / Shorts from scene stills with ffmpeg, uploads them to Blotato |
| `assets/fonts/`, `music/` | Archivo Black (OFL) for on-screen text; your royalty-free tracks for the videos |
| `content_ideas/publishing.py` | Stage 5: formula-driven Blotato publishing and status sync |
| `content_ideas/synthesis.py`, `report.py`, `templates/` | Stage 5: weekly digest (HTML and text email) |
| `content_ideas/analytics.py` | Stage 6: Instagram, LinkedIn and X metrics → Analytics → performance profile |
| `content_ideas/server.py` | FastAPI webhook server |
| `content_ideas/pipeline.py`, `cli.py` | Stage orchestration and CLI |
| `.github/workflows/content-machine.yml` | The live schedule on GitHub Actions (repo root) |
| `GETTING_STARTED.md` | Plain-English setup for Instagram + TikTok |
| `scheduling/` | Alternatives: `n8n-workflow.json`, `crontab.example` |
| `run.sh`, `Dockerfile` | Running and deploying |
| `tests/` | 37 offline tests, with fakes for every external service |

## 1. Setup

Requires Python 3.11 or later.

```bash
cd content-ideas-workflow
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env               # fill in keys (table below)
pytest -q                          # offline check, needs no keys
python -m content_ideas accounts   # lists Blotato account IDs → put them in .env
python -m content_ideas products   # checks the Shopify product feed (lists every print it read)
```

### Keys

| Variable | Used by | Where |
|---|---|---|
| `APIFY_API_TOKEN` | YouTube and Instagram trend ingestion (and LinkedIn, if enabled); Instagram, LinkedIn and X analytics | console.apify.com → Settings → Integrations |
| `TAVILY_API_KEY` (`TAVLY_API_KEY` also accepted) | Daily news search | app.tavily.com |
| `PERPLEXITY_API_KEY` | Structured trend summaries | perplexity.ai → Settings → API |
| `ANTHROPIC_API_KEY` | Scoring, copy, blueprints, digest (or run `ant auth login` once instead) | platform.claude.com |
| `KEY_AI_API_KEY` (`KIE_API_KEY` also accepted) | Images and carousel slides (Kie.ai) | kie.ai/api-key |
| `BLOTATO_API_KEY` | Publishing | Blotato → Settings → API |
| `BLOTATO_INSTAGRAM/TIKTOK_ACCOUNT_ID` (+ `LINKEDIN/YOUTUBE/TWITTER` if enabled) | Publishing | `python -m content_ideas accounts` |
| `NOTION_API_KEY`, `NOTION_PARENT_PAGE_ID` | Production Blueprints | notion.so/profile/integrations (see below) |
| `AIRTABLE_API_KEY`, `AIRTABLE_BASE_ID` | The "Ideas & Trends" base | airtable.com/create/tokens (`data.records:read`, `data.records:write`) |
| `INSTAGRAM_USERNAME`, `LINKEDIN_PROFILE_URL`, `TWITTER_USERNAME` | Analytics (leave one blank to skip it) | your accounts |
| `SMTP_*`, `REPORT_FROM`, `REPORT_TO` | Digest email (`SMTP_EMAIL_CREDENTIALS`) | mail provider (Gmail: App Password) |
| `WEBHOOK_SECRET` | Webhook server auth | generate a long random string |

`OPENAI_API_KEY` appears in `.env.example` as requested, but nothing uses it: Claude is the LLM for
every stage.

### Airtable: the "Ideas & Trends" base

Create one base with four tables. Field names must match exactly. Requests use `typecast`, so
missing single-select options are created automatically.

**Ideas** (Stage 1: team submissions through an Airtable form)

| Field | Type | Notes |
|---|---|---|
| Idea | Single line text | primary field; required on the form |
| Brief | Long text | what, why, which car or print, any context |
| Reference URL | URL | optional inspiration |
| Submitted By | Single line text, or Collaborator | |
| Preferred Formats | Multiple select | options: `Instagram Carousel`, `Instagram Single Image`, `Instagram Reel`, `TikTok Photo Slideshow`, `TikTok Video`, `LinkedIn Post`, `X Thread`, `YouTube Short`, `YouTube Long-form` |
| Status | Single select | `Submitted`, `Scoring`, `Scored` (hide on the form) |
| Score, Topic, AI Feedback, Pipeline Record ID, Notion Blueprint URL | Number / text / long text / text / URL | written back by the machine (hide on the form) |

Then go to **Interfaces → Form** (or the table's **Form view**), add Idea, Brief, Reference URL,
Submitted By and Preferred Formats, and share the link with the team. New rows are picked up by the
next `daily` run. For instant scoring, add the automation in §4.

**Ideas & Trends** (Stage 2 writes here; you approve here)

| Field | Type | Notes |
|---|---|---|
| Title | Single line text | primary field |
| Status | Single select | `New`, `Approved`, `Rejected`, `Generating`, `Generated`, `Error` |
| Score | Number | combined Virality & Relevance Score, 1–10 |
| Virality Score, Relevance Score | Number | components (relevance = fit with the client persona) |
| Performance Boost | Number (decimal) | from analytics feedback, −1 to +1 |
| Topic | Single select | labels from `[scoring] topics` |
| Platform | Single select | YouTube, YouTube Shorts, Instagram, LinkedIn, Web, Manual |
| Source Type | Single select | `Automated`, `Manual` |
| Date | Date | |
| Source URL | URL or text | upsert key (team ideas use `airtable://ideas/rec…`) |
| Thumbnail | Attachment | or URL; set `airtable_thumbnail_field_type = "url"` |
| Key Summary, Content Angle, Description, Error | Long text | Description holds a team idea's brief |
| Author, Submitted By, Idea Record ID | Single line text | |
| Preferred Formats | Multiple select | same options as on Ideas |
| Views, Engagement | Number | |
| Notion Blueprint URL | URL | Stage 3 writes it |

**Content Queue** (Stages 3–5: one row per platform post; review, edit and approve here)

| Field | Type | Notes |
|---|---|---|
| Name | Single line text | primary field |
| Post Text | Long text | paste-ready caption + hashtags (platform hashtag limits applied); edit freely |
| How To Post | Long text | step-by-step posting instructions (manual mode) |
| Status | Single select | `Draft`, `Rendering`, `Ready for Review`, `Needs Video`, `Approved`, `Publishing`, `Scheduled`, `Published`, `Failed` |
| Format | Single select | `instagram_carousel`, `instagram_single`, `instagram_reel`, `linkedin_post`, `twitter_thread`, `tiktok_slideshow`, `tiktok_video`, `youtube_short`, `youtube_long` |
| Platform, Topic | Single select | |
| Hook, Hook Structure, Caption, Hashtags, Call To Action, Angle | Long text | edit freely before approving |
| Thread | Long text | X thread tweets after the opener (the Caption), separated by a line containing `---` |
| Video Scenes | Long text | JSON: one entry per scene (seconds, on-screen text, product photo or AI image prompt) that the automatic video is built from |
| Slides, Image Prompt, Image Prompts Used, Video Script, Video Prompt | Long text | Video Script = scene-by-scene script / YouTube outline |
| YouTube Title | Single line text | |
| Featured Products, Product URLs | Long text | the store's prints this post features, one per line (title / product page) |
| Product Image URL | URL | single images: the product photo used instead of an AI image |
| AI Images | Number | how many of the post's images were AI-rendered (TikTok posts with any are labelled AI-generated) |
| Media | Attachment | product photos and rendered images (Airtable keeps copies) |
| Media URLs | Long text | one URL per line |
| Video URL | URL | **you** add the edited Reel, Short or long-form video here |
| **Post Date** | Date, with time (use GMT/UTC) | when the post should go out |
| **ready_to_post** | Formula | see below |
| Blotato Submission ID, Post URL, Published At, Error | Text / URL / date / long text | |
| Notion Blueprint URL | URL | |
| Trend Title, Trend Source URL, Trend Record ID | Text | link back to the idea |

The `ready_to_post` formula. Your spec, `IF(status="Approved" AND post_date <= NOW(), ...)`, in
Airtable syntax is:

```
IF(
  AND({Status} = "Approved", {Post Date}, NOT(IS_AFTER({Post Date}, NOW()))),
  "POST_NOW",
  "WAIT"
)
```

`python -m content_ideas setup-airtable` creates all four tables and their fields (it needs the
`schema.bases:read` and `schema.bases:write` token scopes, only adds what's missing, and supports
`--dry-run`). Formula fields can't be created through Airtable's API, so add `ready_to_post` by hand.

A blank Post Date means `WAIT`, so nothing posts by accident. Airtable recalculates `NOW()` only
every few minutes (roughly 5–15) while the base is open, and about hourly when it isn't. The
publisher therefore runs every 15 minutes and re-checks Status and Post Date in Python itself, so a
mis-typed formula can't post early.

**Analytics** (Stage 6 writes here)

| Field | Type |
|---|---|
| Post URL | URL (upsert key) |
| Platform | Single select: `Instagram`, `LinkedIn`, `X` |
| Post ID, Caption, Content Record ID | Text |
| Format, Topic, Source | Single select (`Source`: Content Machine / Organic) |
| Published At | Date with time |
| Likes, Comments, Shares, Reposts, Views, Engagement | Number (Engagement = likes + comments + shares + reposts) |
| Engagement Index | Number (decimal): 1.0 = the median for that format |

To see what works, group Analytics by **Topic** (or **Platform**) and show the average
**Engagement Index**.

### Notion: the "Production Blueprints" database

1. In Notion, create a full-page database called **Production Blueprints**. Its title property can
   have any name. Optional properties, filled in when present (the type is detected automatically):
   `Status` (Status or Select; new pages get `Pre-production`), `Score` (Number), `Topic` (Select),
   `Formats` (Multi-select), `Source URL` (URL), `Source Type` (Select), `Airtable Record ID`
   (Text) and `Logline` (Text).
2. Go to notion.so/profile/integrations, create an **internal integration**, and copy its secret
   into `NOTION_API_KEY`.
3. Open the database, then **⋯ → Connections → add your integration**. Without this step the API
   returns 404.
4. Copy the database ID (the 32 characters before `?v=` in its URL) into `NOTION_PARENT_PAGE_ID`.
   If you give a normal page ID instead, blueprints are created as its sub-pages with no properties.

Each blueprint page contains:
* the logline, objective, audience, key message, runtime and deliverables
* creative direction (tone, visual style, palette, music, references)
* a scene-by-scene **script table** (visual, VO/audio, on-screen text)
* a **shot list table** (shot type, framing, lens, movement, kit) plus a to-do checklist
* lighting and audio
* **editing guidelines** (pacing, grade, sound design, captions, transitions, aspect-ratio
  versions, export specs)
* AI video prompts, crew and kit, schedule, distribution plan, CTA, and risks
* links back to the Airtable record and the source

## 2. How it works

### Stage 1: Hybrid ingestion (`daily`)
* **Automated:** YouTube (`streamers/youtube-scraper`) runs on your `[youtube] keywords`
  ("Porsche 911 history", "motorsport history documentary", "JDM legends", "classic car restoration")
  and Instagram (`apify/instagram-scraper` on hashtag pages) on your `[instagram] hashtags`
  (#porsche911, #aircooled, #jdmlegends, #motorsporthistory), both as Apify actors. Tavily runs each
  `[tavily]` query (car reveals, anniversaries, auction records, motorsport history, UK car events) as
  a news search over the last day. LinkedIn (`harvestapi/linkedin-post-search`) and Perplexity
  (`sonar-pro`) are supported but off in the shipped config.
* **Manual:** rows in **Ideas** whose Status is blank or `Submitted` are read and marked `Scoring`,
  so a parallel run skips them. If scoring fails, they go back to `Submitted` with the error in AI
  Feedback.
* Raw results are saved to `output/raw-DATE.json`. If one source fails, the run continues with the
  others and reports a warning.

### Stage 2: Scoring (`daily`, continued)
1. **Hard filters:** YouTube needs at least 2,000 views, Instagram 300 likes + comments and
   LinkedIn 50 engagements. URLs
   seen in earlier runs are skipped. Team ideas and web stories skip the view filter.
2. **Claude** scores items in batches. **Virality** (1–10) is based on momentum and hook strength.
   **Relevance** (1–10) asks whether the `customer_persona` in `config.toml` would stop scrolling
   and want the brand's prints. Each item also gets a topic from your fixed list. Claude also
   sees your accounts' engagement history. Team ideas are always kept, and Claude's feedback on
   them is written back to the Ideas row.
3. **Score** = 0.4 × virality + 0.6 × relevance + performance boost, clamped to 1–10.
4. Items are upserted to **Ideas & Trends**:
   * Automated items get Status `New`, or `Approved` if they reach `auto_approve_min_score`.
   * Team ideas get `generation.manual_ideas_status` (default `Approved`, so they go straight to
     copy).
   * Re-syncing never overwrites a Status you've set.
   * The Ideas row gets `Scored`, its score, topic, feedback and the new record's ID.

### Stage 3: Multi-platform copy and Notion blueprint (`create-posts`, `blueprint`)
* **`create-posts`** takes `Approved` ideas, highest score first, and marks each one `Generating`.
  Claude writes one post per format. For team ideas, the formats come from the idea's Preferred
  Formats; otherwise from `generation.formats`. Every post gets a hook, its **hook structure** (from
  `hook_structures`), a caption, hashtags (always including #SixthGearStudios, #ArtForTheDriven and
  #AutomotiveArt) and a CTA ("link in bio" plus the named print; only offers listed in `[business]
  offers`). Claude also sees the ~40 store products closest to the idea (`products.py`: the public
  `{website}/products.json` feed, cached for 12 hours) and picks the 0-3 each post features. It can
  only choose real product handles: the schema restricts it to the catalogue. Per format:
  * **Instagram:** caption, 6 carousel slides (each either a product photo or an AI image prompt),
    a single image (product photo or AI prompt), and optionally a 30-second Reel script.
  * **TikTok photo slideshow:** 5 vertical slides (hook, one beat per slide, the print), a short
    caption and a title.
  * **LinkedIn:** the viral structure: hook line, re-hook, short skimmable body, one takeaway,
    closing question.
  * **X thread:** an opener plus 6 tweets of 270 characters or fewer.
  * **YouTube Short:** a timestamped script with voiceover, on-screen text, shot list and AI b-roll
    prompt.
  * **YouTube long-form:** an 8-minute outline (cold open, chapters, retention beats, end screen)
    and a title.

  Each post becomes a `Draft` row in Content Queue.
* **`blueprint`** takes `Generated` ideas with no Notion Blueprint URL yet. Claude (at `high`
  effort) writes the production blueprint, and `notion-client` creates the page under Production
  Blueprints, in batches of 100 blocks. Long text is split at Notion's 2,000-character limit. The
  page URL is saved to the idea, to each of its Content Queue posts, and to the original Ideas row.
  The `create_post` webhook runs this step automatically (`notion.auto_create`).

### Stage 4: Media (`generate-media`)
* Slides and single images that feature a product use that product's real photo from the store, as
  is (a product used on several slides shows a different photo each time). Nothing is rendered for them.
* Every other image goes to Kie.ai (`POST /jobs/createTask`, default model `google/nano-banana` at about 1K, 4:5; `nano-banana-pro` at 2K renders slide text better).
  Carousel slides render their headline as typography. The task is polled through
  `GET /jobs/recordInfo`, and results are stored as Airtable attachments, so the links outlive
  Kie's temporary URLs. AI images follow `[media] brand_style`: the site's off-white, near-black and
  racing-red palette, bold condensed uppercase headlines, no manufacturer logos or badges.
* Images and slides done → `Ready for Review`. X threads have no media, so they go straight there.
* **Reels, TikTok videos and Shorts are built automatically** (`[video]`, on by default). Claude
  writes ~7 scenes (2–5 s each); each is one image (a product photo, shown whole on a blurred
  background, or a 9:16 AI image from Kie.ai) with a slow push-in, its on-screen text in Archivo Black
  on a dark box with a racing-red underline, and a 0.4 s crossfade, over a track from `music/`
  (silent if empty). ffmpeg renders a 1080×1920 H.264 MP4 (kept under 14 MB), which is uploaded to
  Blotato as a base64 data URI (`POST /v2/media`, 15 MB limit, as in Blotato's official n8n node);
  the hosted URL goes into **Video URL** and **Media**, and the post goes to `Ready for Review`.
  Publishing reuses that URL. The GitHub workflow installs ffmpeg when it runs `generate-media`.
* Long-form YouTube (and every video when `[video] enabled = false`) → `Needs Video`. The record holds the full script and an AI video
  prompt. Shoot or generate the video, paste its URL into **Video URL**, then approve it.
* If any image fails, the record is set to `Failed` and the reason is written to Error.

### Stage 5: Formula-driven publishing and digest (`publish`, `digest`)
* You review a post, set **Status = Approved** and a **Post Date**. When the Post Date passes,
  `ready_to_post` turns into `POST_NOW`.
* **`publish`** (every 15 minutes) selects `{ready_to_post}='POST_NOW'`, earliest Post Date first,
  then for each record:
  1. Re-checks the record in Python.
  2. Marks it `Publishing`, so an overlapping run can't double-post.
  3. Uploads its media to Blotato (`POST /v2/media`).
  4. Posts it immediately (`POST /v2/posts`):
     * Instagram infers single image vs carousel from the media count; Reels use
       `mediaType: reel`.
     * TikTok: several images make a photo slideshow (with a title and TikTok's own music); posts
       with AI images are sent with `isAiGenerated`.
     * X threads are sent as the opener plus `additionalPosts`, after a 280-character check.
     * LinkedIn posts as you, or as your page if `BLOTATO_LINKEDIN_PAGE_ID` is set.
     * YouTube Shorts and long-form get a title and privacy settings.
* Each run also moves `Scheduled` posts to `Published` (with Post URL and Published At) or to
  `Failed`.
* **`digest`** reads the last 7 days of stored trends. Claude writes the headline, YouTube and
  Instagram insights, and 5 ready-to-post concepts across `[report] concept_formats`. The HTML and text report shows top trends
  with their scores, a "what's working" engagement section from Stage 6, and the concepts. It is
  saved to `output/` and emailed.

### Stage 6: Analytics feedback (`analytics`)
1. Apify scrapes each configured account's recent posts:
   * Instagram: `apify/instagram-scraper`
   * LinkedIn: `harvestapi/linkedin-profile-posts`
   * X: `apidojo/tweet-scraper`

   It collects likes, comments, shares, reposts and views wherever the platform exposes them.
2. Posts are matched to the Content Queue rows that published them, which gives their topic and
   format:
   * Instagram and X match by post ID in the Post URL.
   * LinkedIn matches by caption, because LinkedIn's share and activity IDs differ.

   Claude labels organic posts with a topic.
3. **Engagement** = likes + comments + shares + reposts. A post's **Engagement Index** is its
   engagement divided by the median for its format, so LinkedIn isn't compared with Instagram.
4. Metrics go to SQLite and the **Analytics** table, and `data/performance_profile.json` is rebuilt.
5. On the next `daily` run, topics with 3 or more posts get a −1 to +1 score boost, and Claude's
   scoring prompt includes the history. Topics your audience responds to rise to the top.

## 3. Running

```bash
./run.sh daily                           # Stage 1-2 (all sources incl. team ideas)
./run.sh daily --sources manual          # only new form ideas (cheap; good for frequent runs)
./run.sh daily --ingest-only             # scrape only, no Claude cost (check output/raw-*.json)
./run.sh daily --from-raw output/raw-2026-12-14.json   # re-score without re-scraping
./run.sh create-posts                    # Stage 3 copy for all Approved ideas
./run.sh create-posts --trend recXXXX --formats twitter_thread,linkedin_post
./run.sh blueprint                       # Stage 3 Notion blueprints for Generated ideas
./run.sh blueprint --trend recXXXX
./run.sh generate-media                  # Stage 4 images for Draft posts
./run.sh publish                         # Stage 5: everything whose ready_to_post = POST_NOW
./run.sh publish --record recXXXX        # one record (must be POST_NOW)
./run.sh digest --no-email               # Stage 5 digest
./run.sh analytics                       # Stage 6
./run.sh serve --port 8080               # webhook server
```

Each command prints a JSON summary. Exit codes:

| Code | Meaning |
|---|---|
| `0` | ok |
| `2` | finished, but some records failed or a source was skipped (see the Error field or the log) |
| `3` | nothing to do |
| `1` | failed |

Logs go to the console and to `output/logs/content_machine.log` (JSON lines, rotated).

## 4. Webhooks

```bash
./run.sh serve    # needs WEBHOOK_SECRET in .env
# or: docker build -t content-machine . && docker run --env-file .env -p 8080:8080 -v $PWD/data:/app/data content-machine
```

| Endpoint | Stage | Body (all optional) |
|---|---|---|
| `POST /webhooks/run_daily` | 1–2 | `{"sources": ["youtube","tavily"]}` |
| `POST /webhooks/ingest_ideas` | 1–2 | `{}`: new form ideas only |
| `POST /webhooks/create_post` | 3 | `{"trend_record_id": "rec…", "formats": [...], "notion_blueprint": true, "generate_media": true}` |
| `POST /webhooks/generate_notion_blueprint` | 3 | `{"trend_record_id": "rec…"}` |
| `POST /webhooks/generate_media` | 4 | `{"content_record_id": "rec…"}` |
| `POST /webhooks/publish_content` | 5 | `{"content_record_id": "rec…"}` (the record must be POST_NOW) |
| `POST /webhooks/weekly_digest` | 5 | `{"send_email": true}` |
| `POST /webhooks/fetch_analytics` | 6 | `{}` |
| `GET /jobs/{id}`, `GET /jobs`, `GET /health` | | |

* **Auth:** send `X-Webhook-Secret: <secret>` or `Authorization: Bearer <secret>`. The server
  refuses to start without a secret.
* **Async:** each call returns `202 {"job_id": …}`; poll `/jobs/{id}`. Add `?wait=true` to block
  for up to 5 minutes.
* **One queue per stage:** two publish jobs never run at once. `ingest_ideas` shares the
  `run_daily` queue.
* **Chained stages:** `create_post` chains the blueprint and media steps. A failure in either is
  reported in the result without failing the copy job.
* **Record IDs:** `recordId` is accepted as an alias for the record ID fields.

```bash
curl -X POST "$HOST/webhooks/generate_notion_blueprint?wait=true" \
  -H "X-Webhook-Secret: $WEBHOOK_SECRET" -H "Content-Type: application/json" \
  -d '{"recordId": "recAbc123"}'
```

**n8n runner:** import `scheduling/n8n-workflow.json`:
1. Replace `https://YOUR-CONTENT-MACHINE-HOST` in the HTTP Request nodes.
2. Create a **Header Auth** credential (name `X-Webhook-Secret`, value your secret) and select it
   in each HTTP node.
3. Activate the workflow.

It has a Schedule Trigger for every stage, at the cron timings below, in Europe/London time. It
also has four Webhook triggers that Airtable automations can call: `content-machine/idea-submitted`,
`/idea-approved`, `/blueprint` and `/ready-to-post`, each with `{"recordId": "rec…"}`.

**Airtable automations** (directly, without n8n). Use the **Run script** action:

```js
const { recordId } = input.config();
await fetch("https://YOUR_HOST/webhooks/ENDPOINT", {
  method: "POST",
  headers: { "X-Webhook-Secret": "…", "Content-Type": "application/json" },
  body: JSON.stringify({ recordId }),
});
```

1. *Ideas: when a form is submitted* → `ingest_ideas` (no recordId needed).
2. *Ideas & Trends: when Status = Approved* → `create_post`. This also builds the Notion blueprint
   and renders the images.
3. Publishing needs no automation: the 15-minute `publish` schedule handles it.

## 5. Scheduling

**Claude Code:** `.claude/commands/content-machine.md` adds a slash command. Open Claude Code at the
repo root:

```
/content-machine daily
/content-machine blueprint
/content-machine publish
/content-machine status
/loop 15m /content-machine publish
```

Cloud scheduled tasks (claude.ai/code) also work. Add the keys as environment secrets and allow
these hosts: `api.apify.com`, `api.tavily.com`, `api.perplexity.ai`, `api.anthropic.com`,
`api.kie.ai`, `backend.blotato.com`, `api.notion.com` and `api.airtable.com`. SQLite and the
performance profile don't persist between fresh cloud sessions, so for ongoing operation prefer one
of the options below.

**cron** (always-on Mac, Linux box or VPS): see `scheduling/crontab.example`.

| Stage | When |
|---|---|
| `daily` | 06:17 |
| team-idea pickup | hourly in working hours |
| copy, blueprints and media | every 2 hours |
| `publish` | every 15 minutes |
| digest | Mondays |
| analytics | nightly |

**GitHub Actions** (what SixthGear uses): `.github/workflows/content-machine.yml` at the repo root.
Add the keys as repository secrets; `data/` is cached between runs. To fit free-plan limits
(Airtable API calls, Apify credit) it runs the full trend scrape Mon/Wed/Fri, team ideas and news
daily, copy and images twice a day, `publish` at four posting slots (07:55, 11:55, 16:55, 18:55 UTC),
the digest on Mondays and Instagram analytics on Sundays. Run any command by hand from
**Actions → Content machine → Run workflow**.

**Docker:** run the webhook server on Railway, Fly.io, Render or a VPS, and let n8n or Airtable
call it. Mount a volume at `/app/data`.

## 6. Safety defaults

* Nothing is published unless a person sets `Approved` and a Post Date (`auto_publish = false`).
  With `auto_publish = true`, finished posts are approved with Post Date = now.
* Automated trends aren't auto-approved (`auto_approve_min_score = 0`). Team ideas are, because a
  person already chose them; set `manual_ideas_status = "New"` to review them too.
* Blotato and Kie.ai POSTs are never retried automatically, so a timeout can't double-post or
  double-bill. Reads, Notion and Airtable writes retry with backoff on 429 and 5xx.
* If `publish` fails mid-request (for example, on a network timeout), check Blotato before
  re-approving: the post may have gone through.
* Claude requests use server-side refusal fallback, so a declined request is retried on a fallback
  model instead of stopping the run.

## 7. Before going live

**Checked against official client code:**
* the Blotato endpoints, including X threads through `additionalPosts` (from Blotato's official
  n8n node)
* the Kie.ai `createTask`/`recordInfo` API
* the Tavily search API
* the Notion `2025-09-03` data-source API (official `notion-client` SDK)
* the n8n node parameters (from `n8n-nodes-base`)

**Not run against the real services:** none of these services has been called with real keys yet,
and the Apify actors' input and output formats weren't verified. Check these on the first runs:

1. **Apify actors.** Run `daily --ingest-only` and inspect `output/raw-*.json`. Third-party actors
   rename fields over time. Override any input in `config.toml`; the parsers accept several
   field-name variants.
2. **Analytics actors** (`[analytics.linkedin]`, `[analytics.twitter]`). These weren't verified;
   run `analytics` once and check the Analytics table. Switch `actor_id` or set `actor_input` if a
   platform comes back empty.
3. **Notion.** Run `blueprint --trend recXXXX` on one idea and check the page. If you get 404,
   the integration isn't connected to the database.
4. **Kie.ai model.** The budget model `google/nano-banana` (~$0.02 per image) was checked against
   Kie's model list, but not run. If carousel headlines come out misspelled, switch `[media] model` to
   `nano-banana-pro` with `resolution = "2K"` (~$0.09 per image).
5. **Blotato.** Publish one test post per platform before approving real content. The TikTok
   request fields come from Blotato's official n8n node; set `tiktok_post_as_draft = true` for the
   first one if you'd like to check it in the TikTok app before it goes public.
6. **`setup-airtable`.** Written to Airtable's documented metadata API, but not run against a real
   base. If it reports a field-type error, create that field by hand using the tables above.
7. **Instagram shares** aren't exposed by most scrapers, so Shares often stays empty there.
8. **Shopify product feed.** Written to Shopify's public `/products.json` format, but the store
   couldn't be reached from the build environment. Run `products` once: it lists every print it
   read. If it reads nothing, set `[products] feed_url`.
9. **Automatic videos.** Rendering is tested end to end with ffmpeg here; Blotato's data-URI upload
   comes from its official n8n node but hasn't been called with a real key. Approve one Reel first and
   check it on Instagram.
10. **Instagram hashtag trends** use the same actor as analytics, on hashtag pages. Run
   `daily --sources instagram --ingest-only` and check `output/raw-*.json`.

## 8. Rough monthly running cost (shipped Instagram + TikTok budget settings)

| Service | Estimate |
|---|---|
| Blotato | paid plan (roughly £20–£30) |
| Claude (scoring, copy for a few ideas a week, weekly digest) | ~£5–£15 |
| Kie.ai (`google/nano-banana`, ~$0.02 per image) | ~£2–£5 |
| Apify (small scrapes 3×/week, weekly Instagram analytics) | aim: inside the free monthly credit |
| Tavily (5 basic searches/day) | free plan |
| Airtable, GitHub Actions, Notion, Gmail | free plans |
| Perplexity | off by default |

With every channel and the original settings (daily scraping, `nano-banana-pro`, all formats) expect
roughly $25–70 for Apify, $15–40 for Claude and ~$15 for Kie.ai a month.
