# Sixth Gear Studios: AI Content Ideas Workflow

A weekly pipeline that finds what's performing in commercial video production, scores it for
virality and relevance to Sixth Gear Studios, logs it to SQLite and Airtable, and emails a report
with 5 content concepts you can produce straight away.

```
 Step A: Ingest              Step B: Filter + score        Step C: Store          Step D: Synthesise
┌──────────────────────┐    ┌─────────────────────────┐   ┌──────────────────┐   ┌──────────────────────┐
│ YouTube   (Apify)    │──┐ │ Hard thresholds         │   │ SQLite (always)  │   │ Claude: insights +   │
│ LinkedIn  (Apify)    │──┼▶│ (views ≥ 2,000, etc.)   │──▶│ Airtable upsert  │──▶│ 5 concepts           │
│ Web news (Perplexity)│──┘ │ Claude: virality 1-10,  │   │ (by Source URL)  │   │ HTML + text email    │
└──────────────────────┘    │ relevance 1-10, summary │   └──────────────────┘   │ saved + SMTP         │
                            └─────────────────────────┘                          └──────────────────────┘
```

## What's in the folder

| Path | Purpose |
|---|---|
| `config.toml` | Business profile, keywords, hashtags, LinkedIn profiles, thresholds, Apify actor IDs. Edit this, not the code. |
| `.env.example` | API keys and SMTP settings. Copy it to `.env`. |
| `content_ideas/sources/` | Step A adapters: `youtube.py`, `linkedin.py` (Apify), `perplexity.py` |
| `content_ideas/scoring.py` | Step B: thresholds, then Claude batch scoring with structured JSON output |
| `content_ideas/storage.py` | Step C: SQLite plus optional Airtable upsert |
| `content_ideas/synthesis.py`, `prompts.py` | Step D: Claude writes the insights and the 5 concepts |
| `templates/weekly_report.html.j2` | Email-safe HTML template (table layout, inline styles, mobile-friendly) |
| `templates/weekly_report.txt.j2` | Plain-text version sent alongside the HTML |
| `run_weekly.sh` | One-shot runner: creates the venv on first run and writes logs to `output/` |
| `scheduling/` | Cron and GitHub Actions examples |
| `tests/` | Offline tests with stubbed APIs (no keys needed) |

## 1. Setup (about 10 minutes)

Requires Python 3.11 or newer.

```bash
cd content-ideas-workflow
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env        # then fill in the keys
pytest -q                   # offline check that everything is wired up
```

### API keys (`.env`)

| Variable | Where to get it | Needed for |
|---|---|---|
| `APIFY_API_TOKEN` | console.apify.com → Settings → Integrations | YouTube and LinkedIn scraping |
| `PERPLEXITY_API_KEY` | perplexity.ai → Settings → API | Web trends |
| `ANTHROPIC_API_KEY` | platform.claude.com → API keys (or run `ant auth login` once and leave it blank) | Scoring and concepts |
| `AIRTABLE_API_KEY`, `AIRTABLE_BASE_ID`, `AIRTABLE_TABLE_NAME` | airtable.com/create/tokens (scopes `data.records:read` and `data.records:write`) | Optional Airtable log |
| `SMTP_*`, `REPORT_FROM`, `REPORT_TO` | Your mail provider. For Gmail, use an App Password. | Optional email delivery |

If the Airtable or SMTP values are left blank, those steps are skipped. The report is always saved
to `output/content-ideas-YYYY-MM-DD.html`, and every scored item is always written to
`data/content_ideas.sqlite3`.

### Airtable table

Create a table named **Content Ideas** with these fields. The names must match exactly.

| Field | Type |
|---|---|
| Title | Single line text (primary field) |
| Date | Date |
| Platform | Single select (YouTube, YouTube Shorts, LinkedIn, Web) |
| Virality Score | Number |
| Relevance Score | Number |
| Thumbnail | Attachment (or URL; if so, set `airtable_thumbnail_field_type = "url"` in `config.toml`) |
| Source URL | URL |
| Key Summary | Long text |
| Content Angle | Long text |
| Author | Single line text |
| Views | Number |
| Engagement | Number |

Records are upserted on **Source URL**, so re-running a week updates rows rather than duplicating them.
Only items that meet `min_relevance` are sent to Airtable. SQLite keeps everything that was scored.

### Apify actors

The defaults in `config.toml` are:

* YouTube: [`streamers/youtube-scraper`](https://apify.com/streamers/youtube-scraper)
* LinkedIn hashtag search: [`harvestapi/linkedin-post-search`](https://apify.com/harvestapi/linkedin-post-search)
* LinkedIn profile posts: [`harvestapi/linkedin-profile-posts`](https://apify.com/harvestapi/linkedin-profile-posts)

Third-party actors change their input options over time. Before the first real run, open each
actor's **Input** tab on Apify and check that the option names match `config.toml`. You can override
or add any option under `[youtube.actor_input]`, `[linkedin.search_actor_input]` and
`[linkedin.profile_actor_input]` without changing code. The output parsers accept several common
field names, so switching to a different actor usually works too. To check the output, run
`--ingest-only` and look at `output/raw-*.json`.

Add the LinkedIn profiles and company pages you want to monitor (competitors, creative directors,
agencies) to `profiles = [...]` in `config.toml`.

## 2. Run it

```bash
./run_weekly.sh                                  # full run: scrape, score, store, report, email
./run_weekly.sh --ingest-only                    # scrape only (no Claude cost); check output/raw-*.json
./run_weekly.sh --from-raw output/raw-2026-12-14.json --no-email
                                                 # re-score and re-write the report without re-scraping
./run_weekly.sh --sources youtube,web            # skip LinkedIn this run
./run_weekly.sh --no-airtable --no-email -v      # local dry run with debug logging
```

Exit codes: `0` for success, `1` when nothing was ingested or nothing new passed the filters (or
config is missing), `2` when the report was saved but the email failed.

If one source fails (for example, an Apify actor errors), the run continues with the others and the
failure is shown as a warning at the top of the report.

### Cost per weekly run (roughly)

* **Apify:** depends on the actor's pricing. With the defaults (6 keywords × 25 videos, 5 hashtags ×
  25 posts) it's usually a few dollars. Lower `max_*` in `config.toml` to reduce it.
* **Perplexity:** one `sonar-pro` request.
* **Claude:** scoring 100–200 items in batches of 25 at `low` effort, then one synthesis call at
  `high` effort. This is typically well under a dollar a week. Change the effort settings in `[claude]`.

## 3. Schedule it

### Option A: Claude Code (interactive, on your machine)

The repo includes a slash command at `.claude/commands/content-ideas.md`. Open Claude Code in the
repo root and run:

```
/content-ideas
/content-ideas --sources youtube,web --no-email
```

Claude runs the pipeline, diagnoses any failures, and summarises the headline and concepts in the chat.

To repeat it automatically while a Claude Code session stays open, use `/loop`:

```
/loop 7d /content-ideas
```

### Option B: Claude Code scheduled task (cloud)

In Claude Code on the web (claude.ai/code), ask Claude to *"create a scheduled task that runs
/content-ideas every Monday at 07:12 London time"*. Each run starts a fresh cloud session on this
repo. Before you do this:

1. In the cloud environment's settings, add the API keys as environment secrets. The `.env` file
   isn't committed, so the session won't have it.
2. Allow network access to `api.apify.com`, `api.perplexity.ai`, `api.anthropic.com`,
   `api.airtable.com` and your SMTP host. Cloud environments block hosts that aren't on the list.
3. SQLite history won't carry over between fresh cloud sessions. Use Airtable as the long-term log,
   or set `skip_previously_seen = false`.

### Option C: cron (always-on Mac, Linux box or server)

```bash
crontab -e
# paste the line from scheduling/crontab.example, with your path filled in
```

### Option D: GitHub Actions (no machine needed)

Copy `scheduling/github-actions-weekly.yml` to `.github/workflows/content-ideas-weekly.yml`, then add
the keys as repository secrets (Settings → Secrets and variables → Actions). The workflow runs every
Monday, emails the report, and attaches the HTML report as a downloadable artifact. You can also run
it by hand from the Actions tab.

## 4. Tuning

* **Too much noise:** raise `min_relevance` to 6 or 7, or raise `youtube_min_views`.
* **Too little data:** add keywords or hashtags, or lower `linkedin_min_engagement`. LinkedIn
  engagement is often lower than YouTube views.
* **Off-brand concepts:** edit `[business]` in `config.toml`. The description, audience and tone are
  included in every Claude prompt. The full prompt text is in `content_ideas/prompts.py`.
* **Model:** set `CLAUDE_MODEL` in `.env`. The default is `claude-opus-5-5`. If the model declines a
  request, a server-side fallback re-runs it on another model, so the run doesn't stop.

## How the scoring works

1. **Hard filters (no AI):** YouTube needs at least 2,000 views. LinkedIn needs at least 50
   engagements (likes + comments + reposts). Web news always passes. Items already stored in an
   earlier run are skipped.
2. **Claude scores each item** using views, views per day, engagement rate and post age:
   * **Virality (1–10):** how far the item is outperforming. Momentum counts for more than raw size.
   * **Relevance (1–10):** how useful the item is to Sixth Gear Studios this week.
   * **Key Summary** and **Content Angle:** how the studio could react to the item, remix it, or
     make its own version.
3. Items are ranked by virality × relevance. The top 30 go into the synthesis prompt that writes the
   5 concepts. The concepts cover short-form hooks, LinkedIn thought leadership, YouTube tutorials and
   newsletter highlights, and each one links to the research that inspired it.
