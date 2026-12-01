# ROADMAP — build order

One phase per agent conversation. At the end of each phase: run it locally,
click through it yourself, commit, then start the next phase.

---

## Phase 1 — Design cleanup + landing page
**Goal:** one consistent cyan system; a real public landing page.

> Read DESIGN.md and docs/SPEC.md §3.1 and §3.11. First, put every color token
> from DESIGN.md into the Tailwind theme / CSS variables and replace any
> hard-coded colors in the app (including the cyan-600 sign-in button and zinc
> input colors). Then build the public landing page at `/` to match
> design/landing.png: top nav, paste-first hero with URL input, sample hype
> timeline card, How it works, Features, Pricing (use placeholders for prices),
> FAQ, footer. Move the current new-job screen to `/app`. Make the signed-in
> app use a bottom tab bar on mobile with all 5 destinations. When done, open
> `/` at 1440px and 375px in the browser, screenshot, compare with
> design/landing.png and list + fix differences.

**Done when:** `/` works signed out on desktop and phone; no stray colors.

## Phase 2 — Guest preview + export gate
> Read docs/SPEC.md §1, §2 and §3.2. Implement guest analysis: a signed-out
> user can submit a URL from `/`, sees progress, and lands on `/r/[jobId]`
> matching design/guest-result.png: timeline, top 3 playable clips, remaining
> clips locked, sign-in panel (Twitch, Google, email magic link). Add guest
> rate-limiting (1 per IP/cookie per 24h, max VOD length). On sign-in, attach
> the guest job to the user without re-running or charging. Show the
> explainable reason line and score on every clip (store signals JSON per clip).
> Add `/sample` with a pre-computed demo result. Replace every sign-in-only page
> with real empty states.

**Done when:** the acceptance checklist in SPEC §1 passes.

## Phase 3 — Review & export upgrades
> Read docs/SPEC.md §3.5 and §3.7 and match design/review.png. Add trim
> handles, layout switch (cam top + gameplay / gameplay only / cam only) with a
> one-time facecam box picker per channel, AI title + 2 alternates + hashtags,
> approve/skip, and batch "Export N approved" at 1080×1920 (720p + watermark on
> Free). Rendering runs in the background job queue.

## Phase 4 — Billing + public pricing
> Read docs/SPEC.md §3.10 and §5. Add Stripe Checkout and Customer Portal for
> Free / Creator / Agency plans and non-expiring top-up packs. All credit
> changes go through a credit_ledger table. Public `/pricing` page reuses the
> landing pricing section. Show credits left in the sidebar. Enforce plan limits
> (resolution, watermark, autopilot channel count, templates).

*Fill in prices and credit amounts before this phase.*

## Phase 5 — Channels & autopilot
> Read docs/SPEC.md §3.3, §3.4, §3.9 and match design/channels.png. Add Twitch
> OAuth, connected channels, per-channel autopilot rules, and automatic job
> creation when a stream ends (Twitch EventSub stream.offline, with polling as a
> fallback). Email the user when clips are ready; optional Discord webhook.
> Check the current Twitch API docs for scopes and EventSub setup before coding.

## Phase 6 — Caption templates + posting
> Read docs/SPEC.md §3.6 and §3.8. Build `/app/templates` with 3 presets and a
> custom template editor (font allow-list, colors, position, highlight), applied
> at render time. Then add post destinations, starting with YouTube Shorts, then
> TikTok and Instagram Reels: connect account, post now, schedule, posts queue
> with status. Never auto-post unless the channel's auto-post setting is on.
> Check each platform's current API docs and review requirements first.

---

## Prompts for when things go wrong
- Looks generic / drifting: "Re-read DESIGN.md and compare with design/<x>.png. List every difference, then fix them."
- Agent rewrote working backend: "Revert changes outside the scope of this phase. Reuse the existing <module>."
- Too much at once: "Stop. Give me a plan for just <part> and wait for my OK."
