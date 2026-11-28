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
| Manager files | `../IG/Manager/`: `brand_context.md`, `holds.md`, `calendar.md`, `posted.md`, `Reports/`, `Approvals/` |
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

### `posted <post>`

The owner posted something. Add a row to `posted.md` (date, post, format, folder, the caption as posted,
the link if given). Mark it posted in the batch README and in `calendar.md`. Never guess the date: ask.

### `holds`

Show the hold list in plain words. When the owner answers one, write their answer and the date into its
row in their words, move it to "Answered", and list the posts it unblocks. Don't paraphrase their answer
into a broader one, and don't mark anything answered on your own judgement.

## The approval brief

One file, `../IG/Manager/Approvals/<YYYY-MM-DD>.md`, in this order. Keep it short enough to answer from
a phone.

1. **Holds that need an answer.** One line each: the question, a default you'd suggest, what it unblocks.
2. **Ready to post.** One block per post: name, format, slide filenames in order, the caption exactly as
   it would be pasted, the review verdict and its review folder, the suggested day.
   The owner approves by replying "approve <post>" or edits the caption.
3. **Needs a decision.** Second FIXes, reviewer disagreements, anything a rule can't settle.
4. **Last week.** Three lines from the report: posts shipped against the floor, the best post by
   saves + shares, sessions and orders from Instagram.

Never include a post with an open hold or without a PASS. Say what was left out and why.

## Rules

- Nothing on the live account: no publishing, scheduling, archiving, deleting, editing the bio or
  highlights. If an API is connected later, the owner's "approve <post>" in this session is the only
  thing that allows a publish call, for that exact post.
- Don't run `bwr-visual-review`'s full site or account audit (the 2026-09-27 audit stands); review batches.
- Brand DNA wins over `brand_context.md`. If they disagree, fix the summary and say so.
- 3D renders: hand the request to `bwr-motion` (its own sign-offs apply), and put the final cut through
  `bwr-ig-brand-qa` like any other post.
- The account's standing fixes from the 2026-09-27 audit (pins, bio, category, highlights, Tagged tab,
  the privacy leak in the "New" highlight) are owner tasks. List any still open in the brief once a
  month, not every week.
