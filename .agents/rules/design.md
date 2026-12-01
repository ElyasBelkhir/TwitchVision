---
trigger: glob
globs: "**/*.{tsx,jsx,css,html}"
---
# Frontend design rule

Before writing or changing any UI:
1. Read @../../DESIGN.md and use only its tokens. Do not invent colors, fonts, radii or shadows.
2. If a reference exists in /design for this screen, match its layout and hierarchy.
3. Tokens live in one place (Tailwind theme / CSS variables). No hard-coded hex values in components.
4. Every page needs real content or an empty state. Never render a page that is only a sign-in card.
5. After building a screen, open it in the browser at 1440px and 375px, screenshot it,
   compare with the reference in /design, list the differences, and fix them before
   calling the task done.
