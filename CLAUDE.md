# CLAUDE.md

This repo holds the agents that run the Bad Without Reason Instagram. See `README.md` for the layout.

## Ground rules for any session using these agents

- **Agents never publish, archive, delete, or edit anything on the live account.** Posts go up only
  through the queue, after Kendall runs `ig.sh approve <post-id>` in Terminal. Never write, copy or edit an
  `approval.json`, never try to get around `approve`'s terminal check, and don't run `ig.sh publish-due`
  except with `--dry-run`.
- **Never open, print or copy `.env`.** It holds the Instagram and Shopify tokens.
- **Never clear a HOLD.** Only Kendall marks a hold answered, in their own words, in `IG/Manager/holds.md`.
- **Nothing reaches an approval brief without a Brand QA PASS** in a dated `Instagram/Reviews/` folder.
- **Captions come after review**, from `bwr-voice` ("Instagram captions").
- **Never post or upload `originals/`.** They carry the store's GPS. Only graded, metadata-free JPEGs go out.
- **Secrets** (the Gemini key in `Brand DNA/Visual/.env`, the Instagram, Meta and Shopify tokens) never go in
  this repo, a report, or chat.
- Tests: `python3 -m unittest discover -s tests -t .`. They fake the API, so they never touch the account.
- The brand rules live in Brand DNA (`Visual/01-03`, `Voice/`, the brand book) and in the skills.
  `workspace/brand_context.md` is a summary for quick reads. When they disagree, Brand DNA wins.
  Fix the summary.

## Editing

- Agents and the manager skill are edited here, then linked into Brand DNA by `install.sh`.
- The brand skills (`bwr-voice`, `bwr-visual-review`, `bwr-photoshop-style`, `bwr-motion`, ...) are **not**
  in this repo. They live in `Brand DNA/.claude/skills/`. Change them there.
