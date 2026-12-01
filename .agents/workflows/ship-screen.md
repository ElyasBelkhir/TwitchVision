---
description: Build or fix one screen against its reference design
---

1. Ask which screen (route) and which reference file in /design, if not given.
2. Read DESIGN.md and the matching section of docs/SPEC.md.
3. Write a short plan: components to create or change, tokens used, data needed. Wait for OK.
4. Implement it using only DESIGN.md tokens.
5. Run the dev server, open the route in the browser at 1440px and 375px, and screenshot both.
6. Compare with the reference. List every difference (spacing, type, color, layout, missing states).
7. Fix the differences and screenshot again. Repeat once more if needed.
8. Summarize what changed and anything left that needs a decision.
