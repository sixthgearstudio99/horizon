# Getting started: Instagram + TikTok

This guide gets the content machine running for SixthGear Studios on **Instagram and TikTok**, posting
automatically through Blotato, with every other cost kept as low as possible.

What it does: it watches what car content is taking off (YouTube, Instagram car hashtags, car news),
picks the ideas that suit your prints, and **makes the posts for you**: Instagram carousels,
single-image posts, Reels, TikTok photo slideshows and TikTok videos, in your brand voice. It uses
**real photos of your prints from your Shopify store** where they fit (AI images for the rest), builds
the Reels and TikTok videos itself (each scene a photo with slow movement, your on-screen text in your
brand font, smooth fades, and music), names the print each post features, and posts them when you
approve. Nothing to film.
Your brand, offers and style are already filled in from sixthgearstudios.co.uk (see Step 5). You don't need to install
anything: it all runs on GitHub's servers, and you do everything in your web browser.

Allow about an hour for the first setup.

---

## What it will cost

| Service | Cost |
|---|---|
| Blotato (posts to Instagram and TikTok) | Paid plan, roughly £20–£30 a month |
| Claude (the AI writer) | Pay as you go, roughly £5–£15 a month. You top up credit in advance. |
| Kie.ai (AI images, including video scenes) | About 2p per image, roughly £5–£10 a month with Reels and TikTok videos on |
| Building the videos | Free (done on GitHub's servers) |
| Apify, Tavily, Airtable, GitHub, Notion, Gmail | Free plans (Apify's free $5 a month covers the YouTube and Instagram trend searches as set up) |
| Your Shopify product photos | Free (read from your store's public product feed; no key needed) |

Prices are approximate and change; check each site when you sign up.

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
| 4 | **Kie.ai** – kie.ai | Sign up → add about $5 of credit → **API Key** page → copy it | `KEY_AI_API_KEY` |
| 5 | **Blotato** – blotato.com | Start a plan → **connect your Instagram and your TikTok** accounts (Blotato walks you through it; Instagram usually has to be a Business or Creator account) → **Settings → API** → copy the API key | `BLOTATO_API_KEY` |
| 6 | **Airtable** – airtable.com | Sign up (free) → create an empty base called **Ideas & Trends** → open it and copy the part of the web address that starts with `app` (e.g. `appAbC123…`) | `AIRTABLE_BASE_ID` |
| 7 | **Airtable token** – airtable.com/create/tokens | Create token → add the scopes **data.records:read**, **data.records:write**, **schema.bases:read**, **schema.bases:write** → under Access, add the **Ideas & Trends** base → create and copy | `AIRTABLE_API_KEY` |
| 8 | Your Instagram handle | Without the @, e.g. `sixthgearstudios` | `INSTAGRAM_USERNAME` |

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
   token scope from Step 1, row 7.)

Then add one column by hand, because Airtable doesn't allow programs to create formulas:

5. Open the **Content Queue** table → click **+** at the end of the columns → choose **Formula**.
6. Name it exactly `ready_to_post` and paste this formula:

   ```
   IF(AND({Status} = "Approved", {Post Date}, NOT(IS_AFTER({Post Date}, NOW()))), "POST_NOW", "WAIT")
   ```

7. Save. In plain English: "if this post is approved and its date has arrived, post it now; otherwise wait".

**The ideas form for your team:** open the **Ideas** table → **Views → Form** → add the fields Idea,
Brief, Reference URL, Submitted By and Preferred Formats → share the form link. Anything submitted gets
scored at the next morning run.

---

## Step 4: Find your Blotato account IDs

1. **Actions → Content machine → Run workflow**, type `accounts`, run it.
2. When it finishes, click the run → **run** → open the **Run** step. You'll see a line for Instagram
   and a line for TikTok, each with an ID.
3. Add two more secrets (as in Step 2): `BLOTATO_INSTAGRAM_ACCOUNT_ID` and `BLOTATO_TIKTOK_ACCOUNT_ID`.

---

## Step 5: Check your brand settings and products

Your brand is already described from your website: what you sell, your tagline and voice ("Art for the
driven"), your offers (free UK delivery, buy 2 save 15% / 3+ save 25%, 10% off with the paddock
newsletter, personalised posters, 14-day returns), your colours for AI images (off-white, near-black,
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

## Step 6: Test it

1. **Ideas:** Actions → Run workflow → `daily`. After a few minutes, open the **Ideas & Trends**
   table: it should have scored ideas, best first. (Costs a few pence.)
2. **Posts:** pick an idea you like and set its **Status** to **Approved**. Run `create-posts`, then
   `generate-media`. Open **Content Queue**: you'll see a carousel, a single image, a Reel, a TikTok
   photo slideshow and a TikTok video for that idea. Open a Reel's **Media** to watch the video. **Featured Products** and **Product URLs** show which print each post is
   selling; slides that use a real product photo show it in **Media**.
3. **One test post:** choose the **single image** post. Read the caption, edit anything you like,
   set **Status** to **Approved** and **Post Date** to now. Run `publish`. Check Instagram.

Once that works, you can leave it to run on its own.

---

## Your weekly routine

The machine runs itself on this timetable (UK times in winter; an hour later in summer):

| When | What happens |
|---|---|
| Every morning, 6:17 | Finds and scores new ideas (YouTube and Instagram trends on Mon/Wed/Fri, car news and your team's ideas every day) |
| 9:23 and 15:23 | Writes posts and makes images for ideas you've approved |
| 7:55, 11:55, 16:55, 18:55 | Publishes anything whose date has arrived |
| Monday 7:12 | Sends the weekly summary email |
| Sunday evening | Checks how your Instagram posts did and learns from it |

What you do, a few times a week, in Airtable:

1. **Ideas & Trends:** set Status to **Approved** on ideas you like (or **Rejected**).
2. **Content Queue:** read the drafted posts and edit them if you want.
   * **Everything (carousels, single images, Reels, TikTok slideshows and videos)** is ready once it shows
     **Ready for Review**.
     Set Status to **Approved** and pick a **Post Date**. It goes out at the next posting time after
     that date. Captions say "link in bio", so point your Instagram and TikTok bio link at your store
     (or at the print in **Product URLs** if you're pushing one print that week).
   * **Want to use your own footage instead** (for example unboxing a print or hanging it on a wall)?
     Paste a public link to your video into that post's **Video URL** before approving it: your video
     is posted instead of the automatic one. To switch automatic videos off completely, set
     `enabled = false` under `[video]` in `config.toml`; Reels and TikToks then wait at **Needs Video**
     with a script for you to film.

Nothing is ever posted unless you've set it to Approved and given it a date.

---

## Good to know

* **Posting times.** Posts go out at the next posting slot (7:55, 11:55, 16:55, 18:55) after their Post
  Date, so a post dated 12:00 goes at 16:55. Add or change slots in `.github/workflows/content-machine.yml`.
* **The project is public on GitHub.** Your keys are safe in Secrets, but the run logs in the Actions tab
  can be seen by anyone. Consider making the project private (Settings → General → Danger Zone → Change
  visibility). It stays free: this uses roughly 400–500 of the 2,000 free minutes a month.
* **GitHub pauses schedules on public projects** that have had no changes for 60 days. GitHub emails you
  first; click **Enable workflow** in the Actions tab to restart. (This doesn't apply to private projects.)
* **Airtable's free plan** limits how often programs can use it each month. The timetable above is set
  to stay within it. If Airtable ever reports a limit, reduce the posting slots or upgrade.
* **Music for the videos.** Put a few royalty-free tracks you're allowed to use (for example from the
  YouTube Audio Library or Pixabay Music) in the `content-ideas-workflow/music` folder on GitHub
  (**Add file → Upload files**). Each video gets one. With no tracks, videos are silent. Don't use chart
  songs: Instagram and TikTok mute or remove posts with music the account isn't licensed for.
  Instagram's and TikTok's own in-app music libraries can't be added by an automatic post.
* **Product photos.** Slides and single images that feature a print use your store's own photos, as
  they are (no text is added to them; the caption does the talking). Instagram shows every image in a
  carousel at the shape of the first one, so square or 4:5 product photos look best.
* **AI images and cars.** AI images show cars without badges or logos, and TikTok posts that contain
  AI images are labelled "AI-generated" automatically, as TikTok requires. Check that cars look right
  before approving: enthusiasts spot a wrong detail instantly.
* **Images with text.** The cheaper image model sometimes misspells carousel headlines. Check slides
  before approving. If it happens a lot, change `model` under `[media]` in `config.toml` to
  `nano-banana-pro` (about 9p per image instead of 2p).
* **Something went wrong?** The **Error** column in Airtable says what. For more detail, open the
  latest red run in the Actions tab and read the **Run** step.
