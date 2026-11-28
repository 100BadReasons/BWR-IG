# BWR-IG

Agents that run the Bad Without Reason Instagram (@badwithoutreason). Phase 1 of the design in
the "BWR Instagram manager: design review" doc: one manager playbook and three subagents. They plan
and build posts and report on them. **They never publish, and they never clear a HOLD.** You do both.

## What's here

| Path | What it is |
|---|---|
| `skills/bwr-ig-manager/` | The manager. Your main Claude Code session runs it (`/bwr-ig-manager weekly`) and hands work to the subagents. |
| `agents/bwr-ig-content.md` | Builds a batch: picks frames, grades them in Photoshop, crops, strips metadata. Captions come after review. |
| `agents/bwr-ig-brand-qa.md` | The gate. Runs `bwr-visual-review` on a batch and returns PASS / FIX / CUT per post. |
| `agents/bwr-ig-analytics.md` | Weekly report: what went up, what it did, and what Instagram sent to the Shopify store. Read-only. |
| `workspace/` | Starter copies of the manager's working files. `install.sh` puts them in `IG/Manager/`. |
| `mcp.example.json` | Where the Instagram connection would go. Not active yet. |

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
- links the three agents and the manager skill into `Brand DNA/.claude/`, so edits here show up there;
- copies `workspace/` into `IG/Manager/` without overwriting anything already there.

Run it again after pulling changes. It's safe to repeat.

## A normal week

| When | What |
|---|---|
| Monday | `/bwr-ig-manager weekly`: the analytics report, the open holds, what's ready to post |
| Mid-week | `/bwr-ig-manager build <batch>`: content builds, Brand QA reviews, `bwr-voice` writes captions |
| Thursday | The manager writes one approval brief to `IG/Manager/Approvals/`. You answer it. |
| Through the week | You post what you approved, then tell the manager (`/bwr-ig-manager posted <post>`) |

## Not built yet

- **Phase 2:** a Motion agent that hands Reel briefs to `bwr-motion`; Community (custom-order DMs,
  the Tagged tab, UGC to stories); Growth (the brand book's competitor list, experiments).
- **Phase 3:** Ads, with every ad created paused.
- **Posting through the API.** That needs a Meta app and a long-lived token for the business account
  (see `mcp.example.json`). Until then, you post by hand from the approved folder.
