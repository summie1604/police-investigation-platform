# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users
- **Primary: police investigators** with no machine-learning background. They open a CCTV recording attached to a
  case and need to know, quickly and honestly: did the system flag a possible fight, when, what the camera actually
  captured, how strongly the detector reacted, what it might have missed, and what to look at next. They then record
  a decision (confirmed fight / not a fight / uncertain / insufficient footage) or report a fight the system missed.
- **Secondary: administrators and technical reviewers.** They switch detectors on or off, read provenance (weights
  hash, runtime, configuration), and use the AI Detection Analysis dashboard to understand where the fight detector
  is weak, building a labelled evaluation set from investigator decisions.

## Product Purpose
A locally hosted CCTV investigation platform for a police force. Evidence is hashed, custody-logged and never
modified. Analysis results are leads for a human to verify, never findings. Success for the fight-detection
experience: a non-technical investigator opens a recording, understands the potential incidents, inspects the
footage, reads an evidence-referenced explanation of what the detector may have missed, and makes an informed,
recorded decision.

## Positioning
Two separate AI responsibilities, kept separate on screen and in storage:
1. **X3D-M fight detector**: the only source of fight scores, run unchanged in an isolated, pinned environment.
2. **AI Detection Analyst**: a local model that never detects fights. It examines the detector's output and the
   footage and explains where the detector may be struggling, separating measured facts from hypotheses, always
   citing footage and timestamps. Investigator decisions are the only ground truth.

## Operating Context
- Runs entirely on the force's own hardware (dev: Apple M-series Mac; deploy: Docker Compose). No evidence leaves
  the machine by default. The analyst's vision model (Gemma 4 via Ollama) runs locally; images are never sent to an
  external provider.
- Used inside a case workspace alongside evidence register, chain of custody, timeline, person search, reports.
- Investigators work for long stretches reviewing footage; administrators visit occasionally.

## Capabilities and Constraints
- FastAPI + PostgreSQL backend with a DB job queue and workers; React + Vite frontend; no UI component library.
- X3D-M: original hotel-demo pipeline (centre crop, 32 frames per 4 s window, 2 s stride, 0.7 threshold, 20 s
  grouping). Not tunable. Isolated interpreter, pinned dependencies, weights hash-checked.
- Licence of the X3D-M weights (research/non-commercial wording) and its RWF-2000 training data (no commercial use
  without approval) is unresolved. The user chose to present X3D-M as a standard feature; the risk stays documented.
- MoViNet was removed from the product at the user's request (2026-11-29). The rule-based "altercation" heuristic is
  never used as a substitute for X3D-M.
- No accuracy, precision, recall or F1 without labelled ground truth; every displayed number comes from stored data.
- Original predictions are append-only; reviews and AI analysis are stored separately with an audit trail.

## Brand Commitments
- Restricted police system: sober, credible, non-sensational. Model scores are never presented as confirmed fights,
  crimes or guilt.
- User-pinned visual direction (2026-11-29): dark, sophisticated forensic investigation workspace; deep charcoal and
  near-black grounds; restrained accents; excellent typography; generous spacing; professional data visualisation;
  not a gaming dashboard, not a generic admin template; progressive disclosure of technical detail.

## Evidence on Hand
- Real dev footage: Pune street-fight CCTV (EV-0001, exploratory only, never a test set), `video171.mp4` (EV-0002).
- Stored X3D-M runs for both. No independently labelled fight / non-fight evaluation set exists yet; the product
  must say so rather than invent metrics.

## Product Principles
1. The footage is the evidence; everything else points at it.
2. Say what is measured, what is suggested, and what is unknown, every time.
3. Plain language first, exact numbers one step away.
4. Nothing is overwritten: predictions, reviews and AI analysis each keep their own history.
5. Local and private by default.

## Accessibility & Inclusion
Assumed (not confirmed): WCAG 2.2 AA contrast and full keyboard operation; long review sessions favour low glare and
readable type sizes.
