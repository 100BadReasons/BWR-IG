# CLAUDE.md

This repo holds the agents that run the Bad Without Reason Instagram. See `README.md` for the layout.

## Ground rules for any session using these agents

- **Never publish, schedule, archive, delete, or edit anything on the live account.** Agents build
  files and write briefs. Kendall posts.
- **Never clear a HOLD.** Only Kendall marks a hold answered, in their own words, in `IG/Manager/holds.md`.
- **Nothing reaches an approval brief without a Brand QA PASS** in a dated `Instagram/Reviews/` folder.
- **Captions come after review**, from `bwr-voice` ("Instagram captions").
- **Never post or upload `originals/`.** They carry the store's GPS. Only graded, metadata-free JPEGs go out.
- **Secrets** (the Gemini key in `Brand DNA/Visual/.env`, any Instagram or Meta token) never go in this repo, a
  report, or chat.
- The brand rules live in Brand DNA (`Visual/01-03`, `Voice/`, the brand book) and in the skills.
  `workspace/brand_context.md` is a summary for quick reads. When they disagree, Brand DNA wins.
  Fix the summary.

## Editing

- Agents and the manager skill are edited here, then linked into Brand DNA by `install.sh`.
- The brand skills (`bwr-voice`, `bwr-visual-review`, `bwr-photoshop-style`, `bwr-motion`, ...) are **not**
  in this repo. They live in `Brand DNA/.claude/skills/`. Change them there.
