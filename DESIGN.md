---
name: Investigation Platform
description: Locally hosted CCTV forensic investigation workspace for police investigators.
colors:
  ground: "#121315"
  rail: "#0d0e0f"
  panel: "#1a1b1e"
  panel-raised: "#212226"
  panel-high: "#2a2b30"
  line: "#2c2d32"
  line-strong: "#3a3b41"
  ink: "#ece7dd"
  ink-muted: "#aea898"
  ink-faint: "#8a857a"
  manila: "#c9a86a"
  manila-ink: "#1b160d"
  sage: "#7fb69a"
  brick: "#d0806f"
  slate: "#9aa6b8"
  ochre: "#d9b25b"
typography:
  page-title:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "26px"
    fontWeight: 650
    lineHeight: 1.2
    letterSpacing: "-0.015em"
  section-title:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "17px"
    fontWeight: 620
  count:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "40px"
    fontWeight: 650
    lineHeight: 1.05
    letterSpacing: "-0.02em"
  body:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.55
  small:
    fontFamily: "-apple-system, BlinkMacSystemFont, Segoe UI, Roboto, Helvetica Neue, Arial, sans-serif"
    fontSize: "13px"
    lineHeight: 1.55
rounded:
  sm: "8px"
  md: "12px"
  lg: "16px"
  pill: "999px"
spacing:
  xs: "6px"
  sm: "10px"
  md: "16px"
  lg: "22px"
  page-x: "40px"
components:
  button:
    backgroundColor: "{colors.panel-raised}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "8px 14px"
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.ground}"
    rounded: "{rounded.sm}"
    padding: "8px 14px"
  button-commit:
    backgroundColor: "{colors.manila}"
    textColor: "{colors.manila-ink}"
    rounded: "{rounded.sm}"
    padding: "8px 14px"
  card:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.ink}"
    rounded: "{rounded.md}"
    padding: "18px 20px"
  exhibit-tab:
    backgroundColor: "{colors.manila}"
    textColor: "{colors.manila-ink}"
    rounded: "9px 9px 3px 3px"
    padding: "6px 12px 7px"
  input:
    backgroundColor: "#0f1012"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "8px 11px"
---

# Design System: Investigation Platform

## Overview

**Exhibit Bundle.** The workspace treats each potential incident like a court exhibit: a numbered manila tab standing
up from the recording's full-length timeline, examined, then accepted or set aside. Binder-board charcoal grounds,
warm paper ink and a single manila accent keep a long review session calm and low-glare. Footage is always the
evidence; every other element points at it. Plain language comes first and exact numbers sit one disclosure away.

## Colors

### Primary
- **Manila** `#c9a86a`: exhibit tabs, potential incidents, the commit action (Save decision, Report missed fight), the
  active nav marker, focus rings, the detector's score area. Never decorative.

### Neutral
- Grounds step up in luminance only: ground `#121315` → panel `#1a1b1e` → raised `#212226` → high `#2a2b30`; rail
  `#0d0e0f`. Hairlines `#2c2d32` / `#3a3b41`.
- Ink is warm paper `#ece7dd`; muted `#aea898`; faint `#8a857a` (labels only, never body).

### State colors (meaning only)
- **Sage** `#7fb69a` confirmed by investigator; **brick** `#d0806f` rejected; **slate** `#9aa6b8` dashed = uncertain;
  **ochre** `#d9b25b` dashed = reported missed, and in-progress status.

### Named Rules
- **The Exhibit Rule:** manila marks exactly the things an investigator must act on. If it is not actionable, it is not manila.
- **The Evidence Status Rule:** every AI statement wears one pill: Measured (sage), AI-suggested (ochre) or Not enough evidence (slate).

## Typography

One workhorse system sans for everything; tabular numerals everywhere. Ramp: 40/650 counts, 26/650 page titles,
19/650 incident wording, 17/620 section titles, 15/400 body (1.55), 13 small/notes. Monospace only for hashes and code.
Prose capped near 72ch.

## Layout

236 px rail; page padding 28/40 px; 16 px gaps between cards; two-column workspace (footage 1.55fr, analyst ≥ 360 px)
collapsing to one column below 1180 px; rail becomes a horizontal scroller below 760 px. Four count cards across
(two on phones). The timeline always spans the full content width.

## Elevation & Depth

Depth is tonal (stepped grounds), not shadowed. One soft shadow (`0 1px 2px rgba(0,0,0,.35), 0 8px 24px -12px
rgba(0,0,0,.55)`) lifts only the exhibit tabs and the login panel.

## Shapes

8 px controls, 12 px cards, 16 px timeline and hero panels, pills for status. Exhibit tabs: 9 px top corners, 3 px
bottom, so they read as tabs standing on the track.

## Components

### Buttons
Neutral raised by default; **primary** (paper ink on charcoal text) for navigation actions such as View incident;
**commit** (manila) for decisions that write a record. Ghost for secondary text actions.

### Exhibit timeline (signature)
A 64 px track over the whole recording: the detector's score as a soft manila area with the 0.7 line dashed;
incident segments with state fills; a tab per incident above the track; dashed segments for reported misses; a white
playhead; round-number ticks.

### Incident card
16:9 still with an exhibit number tag, time range and length, plain-language indication, score bar with the exact
score, review state, View incident.

### Finding card
Category icon, title, time range, evidence-status pill, explanation (≤72ch), up to three clickable frames, agree /
reject / note.

### Decision panel
Four large choices in a 2×2 grid (confirmed, not a fight, uncertain, insufficient footage), "Mark as under review",
comment, Save decision, and history.

## Do's and Don'ts

### Do:
- Say what is measured, what is suggested and what is unknown, every time.
- Keep the footage the largest thing on any investigation screen.
- Put exact scores and technical provenance behind a disclosure.

### Don't:
- Don't present a model score as a confirmed fight, a probability of guilt or a finding about a person.
- Don't use colored side stripes, gradient text, glass, or eyebrow labels above headings.
- Don't add a second accent color; state colors carry meaning only.
