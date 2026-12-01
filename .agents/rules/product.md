---
trigger: always_on
---
# Product & engineering guardrails

- The spec is @../../docs/SPEC.md. Build only the current phase from @../../docs/ROADMAP.md.
- Reuse the existing analysis, Whisper captions, ranking and auth code. Do not rewrite working modules.
- Credits only change through the credit_ledger table.
- Download, analysis, rendering and posting run in background jobs, never inside a request handler.
- OAuth tokens and API keys stay server-side and encrypted at rest. Never log them.
- Never post to a social platform without an explicit user action, unless that channel's auto-post setting is on.
- Before using a third-party API (Twitch, YouTube, TikTok, Instagram, Stripe), check its current docs for scopes, quotas and review requirements.
- Ask before adding a new paid service or changing the database provider.
