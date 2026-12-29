# BWR-IG

Agents and tools that run the Bad Without Reason Instagram (@badwithoutreason): one manager playbook,
a comment drafter, five subagents, and `ig.sh`, which reads Instagram stats and posts what you approve.
**Nothing goes up unless you approved that exact post in Terminal, and agents never clear a HOLD.**

## What's here

| Path | What it is |
|---|---|
| `skills/bwr-ig-manager/` | The manager. Your main Claude Code session runs it (`/bwr-ig-manager weekly`) and hands work to the subagents. |
| `skills/bwr-ig-comment/` | Drafts comments on other people's posts and replies under ours, in the brand voice. You paste the post; it hands back three drafts; you post one by hand. It never touches the account. |
| `agents/bwr-ig-content.md` | Builds a batch: picks frames, grades them in Photoshop, crops, strips metadata. Captions come after review. |
| `agents/bwr-ig-stories.md` | Drafts 3 to 5 stories a week from what exists: bench and BTS frames, "DM for customs", drop teasers, UGC reposts (once the Tagged tab is sorted). |
| `agents/bwr-ig-brand-qa.md` | The gate. Runs `bwr-visual-review` on a batch or a week of stories and returns PASS / FIX / CUT per post. |
| `agents/bwr-ig-analytics.md` | Weekly report: what went up, what it did, and what Instagram sent to the Shopify store. Read-only. |
| `agents/bwr-ig-judge.md` | Judges the process itself: scores each stage from making to store, names the one bottleneck, proposes one change to test, and checks whether the last one worked. It proposes; you decide. |
| `workspace/` | Starter copies of the manager's working files. `install.sh` puts them in `IG/Manager/`. |
| `ig/`, `ig.sh` | The Instagram tools (Python standard library only, nothing to install). |
| `scheduler/` | The publisher that runs every 10 minutes on the Mac. |
| `tests/` | `python3 -m unittest discover -s tests -t .` (no network; the API is faked). |

The manager is a skill, not a subagent, because in Claude Code a subagent can't start other
subagents. The main session plays manager and delegates.

## Where it runs

Everything runs on the Mac, in a Claude Code session **started in the Brand DNA folder**:

```
cd "$HOME/Library/Mobile Documents/com~apple~CloudDocs/Desktop/Bad Without Reason/Brand DNA"
claude
```

That's where the skills these agents depend on live (`bwr-voice`, `bwr-visual-review`,
`bwr-photoshop-style`, `bwr-motion`, `bwr-catalog-finish`, `bwr-schematic`), and their paths
(`Instagram/Posts/...`, `Visual/...`) are relative to it.

- The manager's own files live next door, in `IG/Manager/`.
- Posts and reviews stay where the skills already put them: `Brand DNA/Instagram/Posts/` and
  `Brand DNA/Instagram/Reviews/`.
- Final 3D renders still go to the Windows PC through `bwr-motion`.

## Install

```
./install.sh
```

The script:
- links the agents and skills into `Brand DNA/.claude/`, so edits here show up there;
- copies `workspace/` into `IG/Manager/` without overwriting anything already there.

Run it again after pulling changes. It's safe to repeat.

## A normal week

| When | What |
|---|---|
| Monday | `/bwr-ig-manager weekly`: the analytics report, the judge's verdict, the open holds, what's ready to post |
| Mid-week | `/bwr-ig-manager build <batch>`: content builds, Brand QA reviews, `bwr-voice` writes captions |
| Mid-week | `/bwr-ig-manager stories`: next week's stories, through Brand QA |
| Thursday | The manager queues the ready posts and stories and writes one approval brief to `IG/Manager/Approvals/`. |
| When you've read it | You approve each post in Terminal: `~/Code/BWR-IG/ig.sh approve <post-id>` |
| At each post's time | The publisher posts it, logs the link in `posted.md`, and deletes its slides from Shopify Files |

## Instagram tools (`ig.sh`)

Everything reads `.env` in this folder (copy `.env.example`). It holds `IG_ACCESS_TOKEN` and
`IG_BUSINESS_ACCOUNT_ID`, plus the Shopify values below. It is never committed, and the tools never
print the token.

| Command | What it does |
|---|---|
| `./ig.sh whoami` | Checks the token: account name, followers, post count |
| `./ig.sh pull [--week 2026-W48]` | Pulls a week's stats into `IG/Manager/Reports/raw/<week>.json` (default: last week) |
| `./ig.sh queue` / `queue check` | Lists the publish queue and each post's state, or what's wrong with it |
| `./ig.sh approve <post-id>` | **You, in Terminal.** Shows the files and caption; type the id to approve |
| `./ig.sh revoke <post-id>` | Withdraws an approval |
| `./ig.sh stories [--min-interval 3600]` | Saves the numbers of stories that are up now into `IG/Manager/Reports/raw/stories/` (the scheduler runs it hourly) |
| `./ig.sh grid [--limit 60]` | Saves the newest live posts and a copy of each cover image into `IG/Manager/Reports/raw/grid/`, for the dashboard's profile view |
| `./ig.sh audit [--limit 50]` | Saves insights for the newest posts into `IG/Manager/Reports/raw/audit/`. The dashboard ranks them by outlier multiple (reach against the account's median) and shows sends and saves per 100 reached, with "do more" and "stop" notes |
| `./ig.sh months [--count 12]` | Saves account totals for each of the last 12 calendar months (this one to date) into `IG/Manager/Reports/raw/periods/months.json`, for the dashboard's Week / Month / Year dropdown. Views, visits, taps and follows add up; reach and accounts engaged count people once, so a 31-day month uses its last 30 days (Instagram's limit) and the year view shows the average month |
| `./ig.sh dashboard [--out FILE]` | Builds the phone dashboard page from local files, no API calls (below) |
| `./ig.sh limit` | How much of Instagram's 24-hour publishing quota is used |
| `./ig.sh comment-check "<text>" [--reply]` | Offline. Checks a drafted comment for the mechanical rules (length, emoji, "!", capitals, tags, generic words, self-promo, hold words) |
| `./ig.sh publish-due [--dry-run]` | Posts approved posts whose time has come (the scheduler runs this) |

### How approval works

- The manager writes `IG/Manager/Queue/<post-id>/item.json`: the files, caption, time and the Brand QA review.
- `approve` only works when typed by a person in a real terminal. It refuses inside Claude.
- It records a fingerprint of the files, caption, time and collaborators. If any of them changes
  afterwards, the post won't go up until you approve it again.
- After posting, `result.json` holds the link, or the error with the step it failed at (`failed_step`) and
  Instagram's full answer (`error_body`).
- If a video upload reports an error, the publisher waits up to 3 minutes to see whether Instagram got the video
  anyway, and carries on if it did. If not, it tries again in a new container, up to twice. Nothing has been
  published at that point, so it can't post twice. These tries are listed in `upload_failures`.
- Any other failure, or a third failed upload, stays failed until Kendall decides. If the result says
  `maybe_live`, the publish call was already sent: check the account first.

### Stories

A story is a queue item with `"format": "STORIES"`: one 1080x1920 JPEG (no metadata) or one .mp4/.mov.
It's approved the same way, one story at a time.

- Instagram's API takes no caption for a story and can't add link stickers, mentions or polls. Every word
  is in the frame. `approve` shows the words from `story_text`, but open the file before you approve.
- Photo stories are hosted on Shopify Files like photo posts; video stories upload straight from the Mac.
- A story that needs a sticker goes up by hand from the app.

### Image hosting (Shopify Files)

Instagram's API only takes photos from a public link. Just before a photo or carousel post goes up,
the publisher uploads its slides to Shopify Files. They don't appear on the storefront, and it deletes
them once the post is live. Set `SHOPIFY_KEEP_FILES=1` to keep them. Reels upload straight from the Mac.

One-time setup, about 5 minutes (Shopify's Dev Dashboard; the old "Develop apps" custom apps are gone):
1. Shopify admin → **Settings → Apps → Develop apps → Build apps in Dev Dashboard** → **Create app**
   (ours is "Post Photos").
2. **Versions → Create version**. Under **Scopes**, click **Select from list**, search "files" and tick
   `write_files` (Shopify adds `read_files` with it). **Release** the version.
3. Install the app on the store.
4. From the app's **Settings**, put these in `.env` (never in chat):
   ```
   SHOPIFY_STORE=badwithoutreason.myshopify.com
   SHOPIFY_CLIENT_ID=<client id>
   SHOPIFY_CLIENT_SECRET=<client secret>
   ```
The publisher trades the ID and secret for a short-lived admin token at the start of each upload run,
so there's nothing to refresh. A fixed `SHOPIFY_ADMIN_TOKEN` from an older custom app still works and
is used instead if it's set.

### Turn the publisher on

```
./scheduler/install-scheduler.sh        # on: checks every 10 minutes while the Mac is awake
./scheduler/install-scheduler.sh --off  # off
```

It posts only when the Mac is awake and online. A post that comes due while it's asleep goes up at the
next check after it wakes, unless it's more than 6 hours late. Then it waits for you to set a new time
and approve it again. The log is `scheduler/publisher.log`.

### Extra lock (recommended)

So no Claude session can write an approval file by hand, add a deny rule in Claude Code
(`/permissions`, or `Brand DNA/.claude/settings.json`):

```json
{ "permissions": { "deny": ["Write(**/Queue/*/approval.json)", "Edit(**/Queue/*/approval.json)"] } }
```

## Dashboard

A private claude.ai page you can open on your phone (https://claude.ai/artifact/Hqzw8BFvB8RywQCQ4duvtZ): last week's reach, views, accounts engaged,
profile visits, website taps and net follows; every pulled post with saves, shares, save and share
rates and Reel watch time; stories; follower age, gender and city; Instagram traffic and orders on the
store; and the open holds. On the right, an Instagram-style profile previews the queue and
what's built but not queued as they'll sit on the grid, with a feed view (swipeable slides, captions,
holds, and the approve line to copy).

- `ig.sh dashboard` writes one self-contained HTML file (default `IG/Manager/Dashboard/index.html`).
  It reads the raw reports, `Reports/raw/stories/`, `Reports/raw/shopify.json` (saved by the
  analytics agent), the queue, `holds.md`, `posted.md` and `Brand DNA/Instagram/Posts/`.
- Slide previews are shrunk with Pillow if it's installed, otherwise macOS `sips`. Files in an
  `originals/` folder are never read.
- `/bwr-ig-manager weekly` (and `/bwr-ig-manager dashboard`) rebuilds it and republishes it to the same
  link. The page only shows; approving stays in Terminal.

After pulling this change, run `./scheduler/install-scheduler.sh` once so the scheduler also saves
story numbers.

## The judge

`/bwr-ig-manager judge` (also part of `weekly`) answers "is this working, and what would make it grow faster?"

- `ig.sh scorecard` compares the last four finished weeks with the four before, from files already on the
  Mac: posts against the floor, gaps, approvals, failures, reach by format, follows, store sessions. It
  makes no API calls and gives no opinions. It saves `Reports/raw/scorecard/<week>.json`.
- `bwr-ig-judge` reads it and writes one page to `Reports/Judge/<week>.md`.
- Tests live in `IG/Manager/experiments.md`, one open at a time. Nothing starts without your yes.
- It also researches growth and hooks on the web, and reads your **IG Grabs** note in Bear (that note only, and it
  never writes to Bear). Each idea is checked for whether it works for jewelry and whether it fits the brand, then
  kept in `IG/Manager/ideas.md`. Ideas that bend a brand rule are kept and marked, for you to decide.

## Not built yet

- A Motion agent that hands Reel briefs to `bwr-motion`; Community (custom-order DMs, the Tagged tab,
  UGC to stories); Growth (the brand book's competitor list, experiments).
- Ads, with every ad created paused.
- Stories with stickers, links or mentions (the API can't add them).
