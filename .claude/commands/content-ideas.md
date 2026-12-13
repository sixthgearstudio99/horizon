---
description: Run the Sixth Gear Studios weekly AI content ideas workflow and summarise the results
argument-hint: "[extra flags, e.g. --sources youtube,web --no-email]"
---

Run the weekly content ideas workflow in `content-ideas-workflow/`.

1. Check `content-ideas-workflow/.env` exists. If it doesn't, stop and tell me to copy
   `.env.example` to `.env` and fill in the keys. Never print the values in `.env`.
2. Run `content-ideas-workflow/run_weekly.sh $ARGUMENTS` and wait for it to finish.
3. If it fails, read the log in `content-ideas-workflow/output/` and tell me which stage
   failed (ingestion, scoring, storage, synthesis or email) and the likely fix.
4. If it succeeds, open the newest `content-ideas-workflow/output/content-ideas-*.txt` and give me:
   the week headline, the 5 concepts (format, title and hook, one line each), and any
   warnings from the run. Tell me the path of the HTML report.
