# DESIGN.md — TwitchVision

Reference screens live in `/design` (see `design/README.md`). Match them.
When this file and a screenshot disagree, this file wins.

## Look
Dark, focused, "hype" energy. One cyan accent. Video content and the hype
timeline carry the visuals, not decoration.

## Color tokens (define once as CSS variables / Tailwind theme, use nothing else)
| Token            | Value                   | Use                                        |
|------------------|-------------------------|--------------------------------------------|
| bg               | #0B0D10                 | app + page background                      |
| bg-raised        | #0E1014                 | sidebar, top bar, alternate page sections  |
| surface          | #14171C                 | cards, panels, inputs on raised areas      |
| surface-sunken   | #0F1216                 | rows inside panels                         |
| border           | #20252D                 | default 1px borders                        |
| border-strong    | #2E343D                 | inputs, secondary buttons                  |
| track            | #232830                 | progress / slider tracks                   |
| text             | #EDEFF2                 | primary text                               |
| text-secondary   | #C3CAD3                 | labels, nav items                          |
| text-muted       | #9AA3AE                 | meta, captions (lowest allowed grey)       |
| accent           | #22D3EE                 | primary buttons, active nav, clips, rank   |
| accent-hover     | #67E8F9                 | links hover, accent text on dark tint      |
| accent-tint      | rgba(34,211,238,0.12)   | selected chips, status pills               |
| bar-idle         | #3A414C                 | timeline bars outside detected clips       |

- Text on accent is ALWAYS #0B0D10 (never white).
- One accent only. The current "Continue with Email" button uses a darker teal
  (Tailwind cyan-600) and zinc input colors: replace them with the tokens above.

## Type (Google Fonts, already loaded)
- Display / headings: **Unbounded** 500 / 700
- Body / UI: **Geist** 400 / 500 / 600
- Numbers, timestamps, durations, eyebrows: **JetBrains Mono** 400 / 500
- H1: clamp(32px, 5vw, 60px), line-height 1.04, letter-spacing -0.02em
- H2: clamp(26px, 3vw, 36px). Body 14–18px. Labels 13px/500. Meta 11–12px mono.
- Eyebrow: mono 12px, uppercase, letter-spacing 0.08em, accent color.

## Shape & spacing
- Radius: 10–12px controls, 14–18px cards/panels, 20px hero cards
- 4px grid. Card padding 16–24px. Page padding clamp(20px, 4vw, 40px). Max content width 1200px.
- Controls ≥ 44px tall (chips 36–40px). Touch targets ≥ 44px.
- Depth comes from surface contrast. No shadows, no gradients, no glass.

## Components
- **Primary button**: accent bg, #0B0D10 text, 600 weight
- **Secondary button**: transparent, 1px border-strong, text color
- **Segmented control**: bg bg, 1px border, 4px inset, selected item #262B33
- **Signal chip**: pill, accent-tint bg + accent border when on; border-strong when off
- **Toggle**: 44×26, accent track when on, #2E343D when off
- **Hype timeline**: row of thin bars, 2px gap, bottom-aligned; bars inside a
  detected clip = accent, others = bar-idle. Audio strip uses the same pattern.
- **Clip card**: 9:16 thumbnail, rank badge top-left (Unbounded, accent bg),
  reason text under it ("Chat 6× baseline · scream peak"), mono time + score.
- **Locked clip**: same card with a rgba(11,13,16,0.78) overlay, lock icon, "Sign in to see all N".

## Layout
- Signed-in app: left sidebar (desktop) → **bottom tab bar on mobile** with the
  same 3 destinations: Create, My clips, Channels. Plans open from the credits link.
- Guests see the same app. Only Channels and buying a plan ask for sign-in.
- Marketing pages: top nav, centered 1200px container, sections alternate bg / bg-raised.

## Never
- Inter, Roboto, Arial or system-ui as the visible font
- Purple (Twitch's color) anywhere
- Emoji as icons — use lucide-react, 2px stroke
- Gradients, glassmorphism, left-border accent cards, nested cards-in-cards
- A sign-in card as the only content of a page
