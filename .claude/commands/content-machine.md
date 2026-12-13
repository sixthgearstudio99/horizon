---
description: Run a stage of the SixthGear Studios AI content machine and summarise the result
argument-hint: "<daily|create-posts|blueprint|generate-media|publish|digest|analytics|setup-airtable|accounts|products|status> [flags]"
---

Run the SixthGear Studios content machine in `content-ideas-workflow/`. Requested stage: `$ARGUMENTS`
(if empty, use `daily`).

1. Check `content-ideas-workflow/.env` exists. If not, stop and tell me to copy `.env.example`
   to `.env` and fill it in. Never print values from `.env`.
2. If the stage is `status`, don't run anything: read the last 50 lines of
   `content-ideas-workflow/output/logs/content_machine.log` and summarise the most recent run of
   each stage. Otherwise run `content-ideas-workflow/run.sh $ARGUMENTS` and wait for it.
3. Exit codes: 0 = done, 2 = finished with some failures, 3 = nothing to do (not an error),
   1 = failed. On 1 or 2, read the log and tell me which stage/record failed and the likely fix
   (missing key, Airtable field name, Apify actor input, Blotato account ID, Notion integration not
   connected to the database, etc.).
4. Summarise the JSON result in plain English. For `publish`, never re-run it to "retry" without
   asking me: a retry can post twice. If `publish` submitted nothing, check whether any Content Queue
   record has `ready_to_post` = POST_NOW before suggesting a fix. For `blueprint`, list the Notion
   URLs. For `digest`, give me the headline and the 5 concepts
   (format, title, hook) and the path to the HTML report.
