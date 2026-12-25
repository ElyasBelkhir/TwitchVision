# SPEC — TwitchVision v2

Stack today: Next.js (App Router) on Vercel, Tailwind, Geist/Unbounded/JetBrains Mono.
Keep the existing backend (VOD download, chat/audio analysis, Whisper captions,
ranking, credits, email auth). This spec changes the **flow** and adds features
on top. Where it says "existing", reuse what's there; don't rewrite it.

---

## 1. Core change: preview before sign-in

> **Updated Dec 25, 2026 (replaces the guest rules below and §2, and pauses §3.3, §3.4, §3.10):**
> there is no sign-in for now. Each browser stores a session token that opens its own clips.
> There is no landing page: `/` opens Create (replaces the `/` row below and §3.1).
> The app has two pages: Create (`/app`) and My clips (`/clips`). Channels, autopilot and paid
> plans are off because they need accounts. Per run: 3 clips, 24-hour videos
> (4 hours for a custom search, which transcribes the whole video), watermark.
> `GUEST_DAILY_RUN_LIMIT` and `GUEST_TOTAL_DAILY_RUN_LIMIT` switch run caps on (0 = unlimited).

Today every route shows only a sign-in card. New rule:

- Anyone can paste a URL and run an analysis **as a guest**.
- Guests see the hype timeline + the top 3 clips (playable previews).
  Clips 4+ are shown locked. Export, download, captions editor and posting
  require sign-in.
- On sign-in, the guest's job is attached to their account (no re-run, no
  second credit charge).
- Abuse guard: guests get 1 analysis per IP / device per 24h, VOD length cap
  [N] hours. Rate-limit by IP + a signed guest cookie.
- Credits: guests are not charged. Signed-in users are charged when the
  analysis runs (1 credit = 1 minute of source VOD).

**Acceptance**
- [ ] Signed-out visitor on `/` can paste a link, see progress, and land on the result.
- [ ] Result shows timeline, 3 playable clips, N−3 locked cards, sign-in panel.
- [ ] After sign-in the same job appears in Jobs with all clips unlocked.
- [ ] Second guest analysis within 24h prompts sign-in instead.

## 2. Routes

| Route | Auth | Purpose |
|---|---|---|
| `/` | public | Landing: paste-first hero, sample result, how it works, features, pricing, FAQ |
| `/sample` | public | A pre-computed finished result on a demo VOD (no processing) |
| `/r/[jobId]` | public w/ guest cookie or owner | Result page (guest = gated view) |
| `/pricing` | public | Same pricing section as landing, standalone |
| `/app` | user | New clip job (current home) |
| `/app/jobs` | user | Jobs & activity, with empty state |
| `/app/jobs/[id]` | user | Hype timeline + top moments |
| `/app/clips` | user | Review & export queue, with empty state |
| `/app/channels` | user | Connected channels, autopilot rules, post destinations |
| `/app/templates` | user | Caption templates / brand kit |
| `/app/billing` | user | Credits & plans, top-ups, invoices |

Every user page has a real empty state (illustration-free: short text + CTA).
No page may render only a sign-in card.

## 3. Features

### 3.1 Landing page (`/`) — ref `design/landing.png`
Sections in order: top nav (How it works, Features, Pricing, FAQ, Sign in,
Start free) → hero (H1, sub, URL input + "Find my clips", "Try a sample VOD →",
"No sign-up to preview · 10 free credits to export") with hype-timeline card →
How it works (3 steps) → Features (6 cards) → Pricing (3 tiers) → FAQ → footer
with "Not affiliated with Twitch or YouTube."

### 3.2 Explainable hype score
Each clip stores the signals that triggered it and shows a one-line reason:
- `chat_velocity_ratio` (messages/sec vs. stream baseline), `emote_burst`
  (top emote + count), `keyword_hits` (e.g. "CLIP IT", "LMAO", "W"),
  `audio_peak_db` / laughter / scream flags.
- Reason string = top 2 signals, e.g. "Chat 6× baseline · scream peak".
- Score 0–100 shown as a number + bar. Sort by score by default.

### 3.3 Auth
- Add **Twitch OAuth** and **Google OAuth** next to email magic link.
- Twitch OAuth scope for reading the user's own VODs; store the Twitch user id
  so autopilot can find their channel.

### 3.4 Channels & autopilot (`/app/channels`) — ref `design/channels.png`
- Connect Twitch (and later YouTube) channels the user owns.
- Toggle autopilot per channel. When on: when a stream ends (Twitch EventSub
  `stream.offline`, or polling the channel's latest VOD), enqueue a job.
- Rules per channel: min hype score (slider), max clips per stream (5/10/20),
  default caption template, default layout, notify by email / Discord webhook,
  "auto-post without review" (off by default).
- Show last processed VOD + status per channel.
- Plan limits: Free = 0 autopilot channels, Creator = 1, Agency = [N].

### 3.5 Reframe layouts
Per clip and as a channel default: **Cam top + gameplay** (split), **Gameplay
only**, **Cam only**. User marks the facecam rectangle once per channel (drag a
box on a frame); store it and reuse. Face tracking can come later.

### 3.6 Caption templates (`/app/templates`)
- Word-by-word animated captions from the existing Whisper transcript.
- Template = font (from an allow-list), size, fill, stroke, highlight color,
  position (top / middle / bottom), uppercase on/off, keyword highlight on/off.
- 3 presets shipped; Free can't create custom, Creator 1–3, Agency per-client.
- Optional: profanity censor toggle.

### 3.7 Review & export — ref `design/review.png`
Keep the current review screen and add: trim handles, layout switch, caption
template picker, AI title + 2 alternates + hashtags, Approve / Skip,
"Export N approved" (batch), download MP4 (1080×1920).
Free = 720p + watermark; paid = 1080p, no watermark.

### 3.8 Posting & scheduling
- Destinations: YouTube Shorts (YouTube Data API upload), TikTok (Content
  Posting API), Instagram Reels (Instagram Graph API, needs a professional
  account). Ship YouTube first; the others need app review on the platform side.
- Post now or schedule (date/time, user's time zone). Queue table + status.
- Never post without an explicit user action unless "auto-post without review"
  is on for that channel.

### 3.9 Notifications
Email when a job finishes ("12 clips ready from [VOD]") with a deep link.
Optional Discord webhook per channel.

### 3.10 Billing (`/app/billing` + public `/pricing`)
Plans (fill in): Free $0 / [N] credits · Creator [PRICE] / [N] credits ·
Clipper/Agency [PRICE] / [N] credits. Non-expiring top-up packs.
Use Stripe Checkout + Customer Portal. Show credits left in the sidebar.

### 3.11 Mobile
Signed-in app uses a bottom tab bar with all destinations on < 768px.
Landing works at 375px: input and button stack, sections single-column.

### 3.12 Later (not in v2)
Prompted clipping ("find every rage moment"), live `!clip` chat markers,
Kick support, team seats, clip performance analytics.

## 4. Data model (add to existing; adapt names to current schema)

```
users(id, email, twitch_user_id?, google_id?, plan, credits, created_at)
guest_sessions(id, ip_hash, cookie_id, created_at, job_id?)
channels(id, user_id, platform, platform_channel_id, name, avatar_url,
         autopilot bool, min_score int, max_clips int, template_id?,
         layout enum, facecam_box json?, notify_email bool,
         discord_webhook?, autopost bool, last_vod_id?, last_processed_at?)
jobs(id, user_id?, guest_session_id?, channel_id?, source_url, platform,
     duration_s, status enum(queued,downloading,analyzing,rendering,done,failed),
     progress int, credits_charged int, error?, created_at, finished_at?)
clips(id, job_id, rank, start_s, end_s, score int, signals json, reason text,
      title?, alt_titles json?, hashtags json?, layout enum, template_id?,
      status enum(pending,approved,skipped,exported), export_url?)
caption_templates(id, user_id, name, style json, is_preset bool)
destinations(id, user_id, platform, account_name, token_ref, connected_at)
posts(id, clip_id, destination_id, scheduled_at?, posted_at?,
      status enum(scheduled,posting,posted,failed), platform_post_id?, error?)
credit_ledger(id, user_id, delta int, reason, job_id?, created_at)
```

## 5. Non-negotiables
- Credits only move through `credit_ledger` (no direct balance edits).
- OAuth tokens encrypted at rest; never sent to the client.
- Long work (download, analysis, render, posting) runs in a background job
  queue, never in a request handler. UI polls or subscribes for progress.
- Respect platform terms: only clip/post content the user owns or has
  permission for (see FAQ copy).
- Verify every third-party API detail (scopes, quotas, review requirements)
  against the platform's current docs before building on it.
