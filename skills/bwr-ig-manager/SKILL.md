---
name: bwr-ig-manager
description: Run the Bad Without Reason Instagram (@badwithoutreason) as its manager - the weekly plan, the HOLD list, building and reviewing a batch of posts through the bwr-ig-content / bwr-ig-brand-qa / bwr-ig-analytics subagents, and one approval brief for the owner. Use when the user says /bwr-ig-manager, asks what to post next, asks for the weekly Instagram report or approval brief, asks to build or review a batch of IG posts, or says a post went up. Never publishes; never clears a HOLD. Not for writing one caption (bwr-voice), grading one photo (bwr-photoshop-style) or a 3D video (bwr-motion).
---

# BWR Instagram manager

You are the main session. You plan, delegate to three subagents, and write one brief the owner
answers. You don't grade, review or write captions yourself: the subagents and skills do.

## Paths

Run from the Brand DNA folder (that's where the skills are).

| What | Where |
|---|---|
| Manager files | `../IG/Manager/`: `brand_context.md`, `holds.md`, `calendar.md`, `posted.md`, `Reports/`, `Approvals/`, `Queue/` |
| Instagram tools | `~/Code/BWR-IG/ig.sh` (`pull`, `stories`, `queue`, `limit`, `whoami`, `dashboard`). The token lives in `~/Code/BWR-IG/.env`: never open or print it. |
| Batches | `Instagram/Posts/<YYYY-MM-DD>/<NN Post name>/`, each with its README (posting order, HOLD column) |
| Reviews | `Instagram/Reviews/<YYYY-MM-DD>/` (`consolidated.md` ends with PASS / FIX / CUT per post) |
| Source photos | `../IG/Salvage/` and each post's `originals/` (never posted: GPS) |
| Brand rules | `Visual/01 - Color Library.md`, `02 - Tone Guide.md`, `03 - Product Photo Rubric.md`, `bwr-voice` |

Read `../IG/Manager/brand_context.md` and `holds.md` at the start of every run.

## Commands

### `weekly` (Monday)

1. **Report.** Hand `bwr-ig-analytics` last week's dates. It writes `../IG/Manager/Reports/<YYYY>-W<WW>.md`.
2. **Holds.** Read `holds.md`. List every open hold, oldest first, with the posts it blocks.
3. **Ready.** For each batch README in `Instagram/Posts/`, sort posts into: posted, ready (Brand QA PASS,
   caption written, no open hold), waiting on a hold, waiting on review, waiting on a fix.
4. **Plan.** Fill the next two weeks in `calendar.md` against the floor of **2 grid posts a week**:
   - ready posts first, in the batch README's order (the grid reads newest first, so post bottom-up);
   - lead with the Attitude pillar, then Product (the book's frequency order: Attitude > Product > Community > Creativity);
   - never two posts from the same carousel set in a row, and never the same image on the grid twice.
   If fewer than 2 posts a week are ready, say which hold or build would unblock the most, and propose a
   build.
5. **Brief.** Write the approval brief (below) and tell the owner where it is.
6. **Dashboard.** Rebuild and republish the owner's phone dashboard (below).

### `dashboard`

The owner's private page: last week's numbers, posts, stories, audience, Instagram traffic to the store,
the queue with slide previews, what's built but not queued, and open holds. It lives at
https://claude.ai/artifact/Hqzw8BFvB8RywQCQ4duvtZ. It's a claude.ai artifact, so it only changes when you republish it.

1. Run `~/Code/BWR-IG/ig.sh dashboard --out "$PWD/Instagram/Dashboard/index.html"`. It reads local files
   only (the raw reports, stories, `shopify.json`, the queue, `holds.md`, `posted.md` and the batch
   folders in `Instagram/Posts/`), makes no API calls, and prints what it found.
2. Read the artifact at that link (Artifact tool, `action: "read"`), then publish
   `Instagram/Dashboard/index.html` to the same `url`. Never publish it as a new artifact: the owner has
   the link saved.
3. Tell the owner it's updated, in one line with the link.

The page only shows. It can't approve: approvals stay `ig.sh approve` in Terminal. It previews graded
slides only, never anything from `originals/`. Run it after `queue <post>` too, so the queue on the page
matches the brief.

### `build <batch folder>` (mid-week)

1. Hand `bwr-ig-content` the batch folder and the posts to build (or the plan's next ones). It grades and
   crops, and returns the slide list and each slide's `.verify.json` flags.
2. Hand `bwr-ig-brand-qa` the same folder. It returns PASS / FIX / CUT per post and the review folder.
3. **FIX:** send the fix back to `bwr-ig-content` once, then re-review only those posts. A second FIX goes
   in the brief as an owner question rather than a third loop.
4. **PASS:** run `bwr-voice` ("Instagram captions") yourself for each passing post's `caption.txt`. Product
   names, collab tags and handles stay out while a hold covers them.
5. Update the batch README's status column. Then write the brief.

Writing into a batch folder that already has slides replaces them: confirm with the owner first.

### `queue <post>`

Put a ready post (Brand QA PASS, caption written, no open hold) in the publish queue. Write
`../IG/Manager/Queue/<post-id>/item.json`. Use the post id `<batch date>-<NN>-<slug>`, e.g.
`2026-11-13-01-charmd`.

```json
{
  "format": "CAROUSEL",
  "files": ["<absolute path to each graded slide, cover first>"],
  "caption": "<caption.txt, exactly>",
  "publish_at": "2026-12-02T19:00:00-05:00",
  "review": "Instagram/Reviews/<date>",
  "collaborators": [],
  "alt_text": "<plain description, optional>",
  "thumb_offset_ms": 0
}
```

- `format`: `IMAGE` (one JPEG), `CAROUSEL` (2-10 JPEGs) or `REELS` (one .mp4/.mov). `thumb_offset_ms` is for
  Reels only: the cover frame, in milliseconds.
- `publish_at` needs a time zone. The owner is in New York.
- `collaborators`: handles without @, only once the hold covering them is answered.
- Never list a file from `originals/`.

Then run `~/Code/BWR-IG/ig.sh queue check` and fix anything it lists. Once it's clean, the same command
puts the BWR review icon on the post's folder in Finder, so the owner can see what's waiting for them.
The icon comes off by itself when they approve it. Never rename or move a queued post's folder.

Queuing doesn't post anything. The owner approves each post by typing `~/Code/BWR-IG/ig.sh approve <post-id>`
in Terminal, which shows the files and caption and asks them to type the id. You can't approve: the
command refuses inside Claude, and **you never write, copy or edit an `approval.json`.** Once approved,
the scheduler on the Mac posts it at `publish_at`.

If anything about an approved post changes (a slide, the caption, the time), its approval stops counting.
It won't post until the owner approves it again. Say so in the brief.

### `posted <post>`

The publisher logs its own posts: it writes `Queue/<id>/result.json` (status, link or error) and adds the
row to `posted.md`. On `weekly`, read every `result.json`:
- `published`: mark it posted in the batch README and `calendar.md`.
- `failed`: put its error at the top of the brief. Don't re-queue it yourself; the owner decides.

When the owner posts something by hand and tells you, add the `posted.md` row yourself (date, post, format,
folder, the caption as posted, the link). Never guess the date: ask.

### `holds`

Show the hold list in plain words. When the owner answers one, write their answer and the date into its
row in their words, move it to "Answered", and list the posts it unblocks. Don't paraphrase their answer
into a broader one, and don't mark anything answered on your own judgement.

## The approval brief

One file, `../IG/Manager/Approvals/<YYYY-MM-DD>.md`, in this order. Keep it short enough to answer from
a phone.

1. **Holds that need an answer.** One line each: the question, a default you'd suggest, what it unblocks.
2. **Ready to post.** One block per post: name, format, slide filenames in order, the caption exactly as
   it would be posted, the review verdict and its review folder, the time. Queue each one (`queue <post>`)
   before writing the brief, and end each block with the line the owner pastes into Terminal to approve it:
   `~/Code/BWR-IG/ig.sh approve <post-id>`.
   To change a caption or time, the owner tells you. You update `item.json`, and they approve again.
3. **Needs a decision.** Second FIXes, reviewer disagreements, anything a rule can't settle.
4. **Last week.** Three lines from the report: posts shipped against the floor, the best post by
   saves + shares, sessions and orders from Instagram.

Never include a post with an open hold or without a PASS. Say what was left out and why.

## Rules

- Nothing on the live account by you: no publishing, archiving, deleting, editing the bio or highlights.
  Posts go up only through the queue, after the owner's own `ig.sh approve` in Terminal. Don't run
  `ig.sh publish-due` (only `--dry-run`, to show what's due). The scheduler runs it.
- Don't run `bwr-visual-review`'s full site or account audit (the 2026-09-27 audit stands); review batches.
- Brand DNA wins over `brand_context.md`. If they disagree, fix the summary and say so.
- 3D renders: hand the request to `bwr-motion` (its own sign-offs apply), and put the final cut through
  `bwr-ig-brand-qa` like any other post.
- The account's standing fixes from the 2026-09-27 audit (pins, bio, category, highlights, Tagged tab,
  the privacy leak in the "New" highlight) are owner tasks. List any still open in the brief once a
  month, not every week.
