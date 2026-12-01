# TwitchVision v2 — handoff kit (start here)

Everything an agent (Antigravity, Claude Code, Cursor) needs to build the next
version of TwitchVision. Drop this folder's contents into the repo root.

## What's in here

| File | What it is |
|---|---|
| `DESIGN.md` | Visual source of truth: tokens, type, components, "never do" list |
| `docs/SPEC.md` | What to build: features, routes, data model, integrations, acceptance criteria |
| `docs/ROADMAP.md` | Build order in 6 phases, each with a copy-paste prompt for the agent |
| `.agents/rules/design.md` | Always-on rule for UI files: follow DESIGN.md, match screenshots, self-check in browser |
| `.agents/rules/product.md` | Engineering guardrails: credits, auth gating, jobs, secrets |
| `.agents/workflows/ship-screen.md` | `/ship-screen` slash command: build one screen against its reference |
| `design/README.md` | Which canvas artboards to screenshot into `design/` |

## How to use it

1. Copy everything into the repo root and commit it.
2. Screenshot the artboards listed in `design/README.md` into `design/`.
3. Open `docs/ROADMAP.md` and paste the Phase 1 prompt into Antigravity.
   Do one phase per agent conversation. Review and test before the next phase.
4. When the agent drifts on looks, say: "Re-read DESIGN.md and compare with design/<file>.png."

## Decisions still open (fill these in before Phase 4)

- [ ] Plan prices and monthly credit amounts (marked `[PRICE]` / `[N]` in the spec)
- [ ] Final product name. "Twitch" in a product name likely conflicts with Twitch's
      brand guidelines; rename before launch if possible.
- [ ] Which post destinations ship first (TikTok, YouTube Shorts, Instagram Reels)
