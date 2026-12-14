# Getting started: Instagram + TikTok

This guide gets the content machine running for SixthGear Studios on **Instagram and TikTok**, as close
to free as possible: the machine makes every post, and **you post them yourself** from the Airtable app
on your phone (a minute or two per post).

What it does: it watches what car content is taking off (YouTube, Instagram car hashtags, car news),
picks the ideas that suit your prints, and **makes the posts for you**: Instagram carousels,
single-image posts, Reels, TikTok photo slideshows and TikTok videos, in your brand voice. It uses
**real photos of your prints from your Shopify store**, plus clean brand text slides (off-white, bold
headline, red line) for the rest, builds the Reels and TikTok videos itself (each scene a photo or text
slide with slow movement and fades), and gives each post a ready-to-paste caption with hashtags and
step-by-step "how to post" instructions. Nothing to film, nothing to write.
Your brand, offers and style are already filled in from sixthgearstudios.co.uk (see Step 4). You don't need to install
anything: it all runs on GitHub's servers, and you do everything in your web browser.

Allow about an hour for the first setup.

---

## What it will cost

| Service | Cost |
|---|---|
| Claude (the AI writer, on its best model) | Pay as you go, roughly £8 a month (one idea → 5 posts a day). You top up credit in advance. |
| Images, text slides and videos | Free (made on GitHub's servers) |
| Posting | Free: you post yourself |
| Apify, Tavily, Airtable, GitHub, Notion, Gmail | Free plans (Apify's free $5 a month covers the YouTube and Instagram trend searches as set up) |
| Your Shopify product photos | Free (read from your store's public product feed; no key needed) |

**Roughly £8 a month in total.** Prices are approximate and change; check each site when you sign up.

Optional extras, off by default: AI images of cars (Kie.ai, about 2p each, roughly £5 a month: set
`ai_images = true` under `[media]` and add `KEY_AI_API_KEY`), and automatic posting (Blotato, roughly
£20–£30 a month: set `mode = "blotato"` under `[publishing]`; see the README).

---

## Step 1: Sign up and collect your keys

A "key" (or "token") is a long password that lets the program use a service on your behalf. For each
service below, sign up, find the key and paste it somewhere safe for Step 2. **Never put a key in any
file in this project** (the project is on GitHub, so files there may be public).

| # | Service | What to do | You'll save it as |
|---|---|---|---|
| 1 | **Claude** – console.anthropic.com | Sign up → **Billing**: add £10 of credit → **API keys** → Create key. Tip: under **Limits**, set a monthly spend limit (e.g. £20) so it can never surprise you. | `ANTHROPIC_API_KEY` |
| 2 | **Apify** – apify.com | Sign up (free) → **Settings → API & Integrations** → copy your personal API token | `APIFY_API_TOKEN` |
| 3 | **Tavily** – app.tavily.com | Sign up (free) → copy the API key on the dashboard | `TAVILY_API_KEY` |
| 4 | **Airtable** – airtable.com | Sign up (free) → create an empty base called **Ideas & Trends** → open it and copy the part of the web address that starts with `app` (e.g. `appAbC123…`) | `AIRTABLE_BASE_ID` |
| 5 | **Airtable token** – airtable.com/create/tokens | Create token → add the scopes **data.records:read**, **data.records:write**, **schema.bases:read**, **schema.bases:write** → under Access, add the **Ideas & Trends** base → create and copy | `AIRTABLE_API_KEY` |
| 6 | Your Instagram handle | Without the @, e.g. `sixthgearstudios` | `INSTAGRAM_USERNAME` |

**Optional – the Monday summary email (Gmail):** turn on 2-Step Verification on your Google account,
then create an **App password** (myaccount.google.com → Security → App passwords). Save:
`SMTP_HOST` = `smtp.gmail.com`, `SMTP_USERNAME` = your Gmail address, `SMTP_PASSWORD` = the app password,
`REPORT_FROM` = your Gmail address, `REPORT_TO` = where you want the email sent. Skip this and you just
won't get the weekly email.

**Optional – Notion filming plans:** see "Notion" in the README. Skip it and everything else still works.

---

## Step 2: Put the keys into GitHub

1. Go to **github.com/sixthgearstudio99/horizon**.
2. Click **Settings** → **Secrets and variables** → **Actions** → **New repository secret**.
3. For each key, type the name exactly as in the right-hand column above (capitals and underscores
   matter), paste the key as the value, and click **Add secret**.

GitHub keeps these hidden, even from people who can see the project.

---

## Step 3: Create the Airtable tables (one click)

1. In the project on GitHub, click the **Actions** tab. If GitHub asks, click to enable workflows.
2. On the left, click **Content machine**, then **Run workflow** (on the right).
3. In the box, replace `daily` with `setup-airtable` and click the green **Run workflow** button.
4. After a minute, refresh: a green tick means it worked. Your Ideas & Trends base now has four tables:
   **Ideas**, **Ideas & Trends**, **Content Queue** and **Analytics**.
   (A red cross? Click it, open the step called **Run**, and read the message. It's usually a missing
   token scope from Step 1, row 5.)

**A "Ready to post" view (recommended):** in **Content Queue**, click **Views → + Grid** (or Gallery),
name it "Ready to post", and add a filter: Status *is* Ready for Review. Show the fields Name, Media,
Post Text, How To Post and Status. This is the list you work through on your phone.

**The ideas form for your team:** open the **Ideas** table → **Views → Form** → add the fields Idea,
Brief, Reference URL, Submitted By and Preferred Formats → share the form link. Anything submitted gets
scored at the next morning run.

---

## Step 4: Check your brand settings and products

Your brand is already described from your website: what you sell, your tagline and voice ("Art for the
driven"), your offers (free UK delivery, buy 2 save 15% / 3+ save 25%, 10% off with the paddock
newsletter, personalised posters, 14-day returns), your colours (off-white, near-black,
racing red), and rules such as "never imply a car maker endorses us" and "no manufacturer logos".

1. In the project on GitHub, open `content-ideas-workflow/config.toml` and click the pencil icon (Edit).
2. Read the `[business]` section at the top and change anything that's wrong. In particular:
   * `customer_persona`: the AI scores every idea by asking "would this person stop scrolling, and want
     a print?". The example is "Tom, 36, Golf R owner who dreams of an air-cooled 911". Rewrite it to
     match your real best customers.
   * `offers`: keep this list current. The AI only ever mentions offers from this list, so remove one
     when it ends (and add seasonal ones, such as a Christmas delivery cut-off, while they're on).
3. Further down, `[instagram] hashtags` and `[youtube] keywords` decide which trends it watches. Swap in
   the cars and eras your best-selling prints cover.
4. Click **Commit changes**.

Then check it can read your products: **Actions → Content machine → Run workflow**, type `products`,
run it, and open the **Run** step. You should see each print with its number of photos and its link.
If it says no products were read, tell me what the error says.

---

## Step 5: Test it

1. **Ideas:** Actions → Run workflow → `daily`. After a few minutes, open the **Ideas & Trends**
   table: it should have scored ideas, best first. (Costs a few pence.)
2. **Posts:** pick an idea you like and set its **Status** to **Approved**. Run `create-posts`, then
   `generate-media`. Open **Content Queue**: you'll see a carousel, a single image, a Reel, a TikTok
   photo slideshow and a TikTok video for that idea. **Media** holds the images or video,
   **Post Text** the caption and hashtags, **How To Post** the steps, and **Featured Products** /
   **Product URLs** which print each post is selling.
3. **One test post:** on your phone, open the Airtable app → Content Queue → the single image post.
   Follow its **How To Post** steps: download the image, copy the Post Text, post on Instagram. Then set
   Status to **Published** and paste the post's link into **Post URL**.

Once that works, you can leave it to run on its own.

---

## Step 6: Start it every day with cron-job.org (free, 10 minutes)

GitHub's own scheduler started runs hours late, or not at all, so a free outside service starts them.

1. **A GitHub token that can only start this workflow.** github.com → your picture → **Settings →
   Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
   Name: `cron-job.org`. Expiration: the longest offered (put a reminder in your calendar to renew it).
   Repository access: **Only select repositories → horizon**. Permissions → Repository permissions →
   **Actions: Read and write**. Generate, and copy the token (starts `github_pat_`).
2. **Sign up at cron-job.org** (free). Settings: set your time zone to **Europe/London**.
3. **Create 3 cron jobs** (Create cronjob). For each one:
   * URL: `https://api.github.com/repos/sixthgearstudio99/horizon/actions/workflows/content-machine.yml/dispatches`
   * Schedule: as in the table below (choose **Custom** for the Sunday one).
   * **Advanced** tab: Request method **POST**. Headers (Add header, one at a time):
     `Authorization` = `Bearer ` followed by your token · `Accept` = `application/vnd.github+json` ·
     `Content-Type` = `application/json`. Request body: the text in the table.

| Title | When | Request body |
|---|---|---|
| Ideas | Every day 06:17 | `{"ref":"main","inputs":{"command":"morning-ideas"}}` |
| Posts | Every day 09:23 | `{"ref":"main","inputs":{"command":"create-posts;generate-media;publish"}}` |
| Analytics | Sundays 21:37 | `{"ref":"main","inputs":{"command":"analytics"}}` |

4. Click **Test run** on the Posts job: GitHub answers **204** and a new run appears in the Actions tab.
   (401 = the token is wrong; 404 or 403 = the token isn't allowed into horizon or lacks Actions access.)

## Step 7: Automatic posting with Blotato (optional, about $29/month)

Without this you post from Airtable yourself (the daily routine below). With it, posts go out on their own.

1. Sign up at **blotato.com**, connect your **Instagram** (a professional account linked to a Facebook
   Page) and **TikTok** accounts, then Settings → **API** → copy the API key.
2. GitHub → Settings → Secrets and variables → Actions → New repository secret: `BLOTATO_API_KEY`.
3. Actions → Content machine → Run workflow → `accounts`. The run lists your connected accounts and
   their IDs: add them as secrets `BLOTATO_INSTAGRAM_ACCOUNT_ID` and `BLOTATO_TIKTOK_ACCOUNT_ID`.
4. That's it: from the next 9:23 run, posts are made and scheduled at the times above, and their status
   and link fill in on Airtable (Scheduled → Published) on the next day's run. To check a post before it
   goes out, set `auto_publish = false` under `[publishing]`: posts then wait for you to set Status to
   Approved and a Post Date.

---

## Your weekly routine

The machine runs on this timetable (UK times, all year), started by cron-job.org (step 6 below):

| When | What happens |
|---|---|
| Every morning, 6:17 | Finds and scores new ideas (YouTube and Instagram trends on Mon/Wed/Fri, car news and your team's ideas every day). Mondays also send the weekly summary email, if email is set up |
| 9:23 | Makes the day's posts (the best new idea, or one you approved): copy, images and videos. With Blotato set up, it also schedules them: Instagram at 12:30, 18:00 and 20:00, TikTok at 17:00 and 19:30 (change these in `post_times` under `[publishing]`) |
| Sunday 21:37 | Checks how your Instagram posts did and learns from it |

Ideas scoring 8/10 or more are made into posts automatically (one idea a day). You can also set
Status to **Approved** on any idea in **Ideas & Trends** that you like; it's made next.

**Without Blotato, what you do each day, on your phone (about 10 minutes):**

1. Open the Airtable app → **Content Queue** → your "Ready to post" view.
2. For each post you want to use: download what's in **Media**, copy the **Post Text**, and follow the
   **How To Post** steps in Instagram or TikTok. Edit the text first if you like: just change Post Text.
   Add a trending sound from the app's own music library: that's a big plus of posting yourself.
3. Set Status to **Published** and paste the post's link into **Post URL**. (Forgot? The Sunday check
   spots Instagram posts whose caption matches and fills them in for you.)

Don't want a post? Set its Status to anything else (for example Failed), or just ignore it. Captions
say "link in bio", so point your Instagram and TikTok bio link at your store (or at the print in
**Product URLs** if you're pushing one print that week). Want to use your own footage (unboxing a
print, hanging it)? Post that instead with the same Post Text.

---

## Good to know

* **Fewer or more posts.** `max_trends_per_run` (under `[generation]`) is how many ideas become posts
  each day, and `formats` which kinds of post each idea gets. Each idea costs roughly 20p of Claude.
* **The project is public on GitHub.** Your keys are safe in Secrets, but the run logs in the Actions tab
  can be seen by anyone. Consider making the project private (Settings → General → Danger Zone → Change
  visibility). It stays free: this uses roughly 300–400 of the 2,000 free minutes a month.
* **Airtable's free plan** limits how often programs can use it each month. The timetable above is set
  to stay within it. If Airtable ever reports a limit, reduce the posting slots or upgrade.
* **Music.** Videos come out silent, so you add a trending sound in Instagram or TikTok when you post
  (the How To Post steps remind you). If you'd rather have music built in, put royalty-free tracks in
  the `content-ideas-workflow/music` folder on GitHub; don't use chart songs.
* **Product photos.** Slides and single images that feature a print use your store's own photos, as
  they are (no text is added to them; the caption does the talking). Instagram shows every image in a
  carousel at the shape of the first one, so square or 4:5 product photos look best.
* **Videos and Airtable.** Videos are stored in Airtable, which accepts files up to 5 MB, so they're
  compressed a little to fit. If one fails with a size error, lower `reel_scenes` in `config.toml`.
* **If you turn on AI images:** they show cars without badges or logos, and the How To Post steps tell
  you to switch on TikTok's "AI-generated content" label for those posts. Check that cars look right:
  enthusiasts spot a wrong detail instantly.
* **Images with text.** The cheaper image model sometimes misspells carousel headlines. Check slides
  before approving. If it happens a lot, change `model` under `[media]` in `config.toml` to
  `nano-banana-pro` (about 9p per image instead of 2p).
* **Something went wrong?** The **Error** column in Airtable says what. For more detail, open the
  latest red run in the Actions tab and read the **Run** step.
