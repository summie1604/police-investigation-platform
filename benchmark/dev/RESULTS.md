# Development-set results (pip_devset, 142 UCF-Crime training clips; locked test set not touched)

Pipeline: 142/142 clips ingested, 756/756 jobs succeeded.

## Fight corroboration (benchmark/dev/fight_candidates.py -> results/fight_candidates.json)

Decision rule (fixed in docs/25 before running): lowest FPR with recall >= baseline recall; ties -> fewest parts.

| Candidate | Recall | FPR | Precision |
|---|---|---|---|
| F0 baseline (none) | 28/31 = 0.90 | 29/84 = 0.35 | 0.49 |
| F1 persist 2 windows | 27/31 = 0.87 | 22/84 = 0.26 | 0.55 |
| F2 >=2 people 25% | 21/31 = 0.68 | 6/84 = 0.07 | 0.78 |
| F3 contact 10% | 23/31 = 0.74 | 6/84 = 0.07 | 0.79 |
| F6 persist2 OR people25 | 28/31 = 0.90 | 23/84 = 0.27 | 0.55 |
| **F6 persist2 OR contact10 (chosen)** | 28/31 = 0.90 | 23/84 = 0.27 | 0.55 |

Only the two OR combinations keep baseline recall. They are identical on this dev set (same clips); the harness broke the
tie by name, so the choice between them is arbitrary and is reported as such. Expected effect: FPR 0.35 -> 0.27, a modest
cut. The strong filters (F2, F3) cut FPR to ~0.07 but lose 5-8 of 31 fights, which the pre-registered rule does not allow.

## Item handling, clip level (benchmark/dev/item_candidates.py -> results/item_candidates.json)

| Variant | Clip recall | Clip precision | Clip FPR | Median episode |
|---|---|---|---|---|
| I0 v1 | 14/26 = 0.54 | 0.61 | 9/40 = 0.23 | 15.6 s |
| I1 localise | 0.54 | 0.61 | 0.23 | 8.0 s |
| I2 dwell 4 s | 17/26 = 0.65 | 0.59 | 12/40 = 0.30 | 10.8 s |
| I3 rejoin | 13/26 = 0.50 | 0.59 | 0.23 | 15.6 s |
| I5 all (v2) | 17/26 = 0.65 | 0.59 | 12/40 = 0.30 | 6.0 s |

No variant chosen: the rule needs event recall, which needs the manual time labels (annotation handoff pending).
I5 and I2 stay inside the precision floor (0.61 - 0.05 = 0.56).

## Firearm, video level (benchmark/dev/firearm_video_analysis.py -> results/firearm_video_analysis.json)

27 Shooting clips (positive) vs 84 Normal/Burglary/Shoplifting/Stealing clips (negative). Scores from the PAWS model
(unchanged) at 4 fps; 2 fps = every other frame. Alert = N frames >= 0.40 within 4 s, shown if its best score reaches
the display threshold. Votes are counted per clip, not per track (the platform counts per track), so false alarms here
are an upper bound. Cells: positive clips shown / negative clips shown.

| Variant | display 0.60 | display 0.66 | display 0.77 |
|---|---|---|---|
| G0 v1 (2 fps, 3 hits) | 6/27, 26/84 | 5/27, 22/84 | 3/27, 12/84 |
| G0 2 fps, 2 hits | 9/27, 32/84 | 6/27, 27/84 | 3/27, 17/84 |
| G0 4 fps, 3 hits | 11/27, 39/84 | 9/27, 36/84 | 5/27, 18/84 |
| G4 CLAHE 4 fps, 2 hits | 14/27, 51/84 | 10/27, 43/84 | 7/27, 25/84 |
| G5 person 0.25, 2 fps, 3 hits | 7/27, 28/84 | 6/27, 24/84 | 4/27, 13/84 |

Selection (derived from the docs/25 acceptance limit, since no firearm-specific rule was pre-registered): highest
recall with negative FPR <= 0.17. Only display 0.77 meets the FPR limit; there the best is G5 at 4/27 vs v1's 3/27
(one clip, well inside the noise).

**Decision: firearm stays at v1.** Lowering the display threshold to 0.66 (which Mock Attack frames suggested) does not
transfer to UCF video: false alarms almost double (12 -> 22 of 84). 4 fps and 2-hit rules find more guns but push FPR
past the limit. G5's one-clip gain is not implementable as tested: the platform's firearm crops come from ByteTrack
person tracks at 0.40, so 0.25 would change tracking for every detector. No variant reaches the acceptance target
(>= 5/23 shown at FPR <= 0.17). The remaining lever is the separate decision G (fine-tuning on labelled CCTV gun data),
which needs a licence review and your approval.

## Gemma on dev firearm detections (separate; never used to filter or score)

Shown detections (>= 0.77) that Gemma checked: 42 (results/gemma_firearm_dev.json).

| Clip truth | Shown | Not supported | Uncertain | Insufficient evidence | Failed | Confirmed |
|---|---|---|---|---|---|---|
| Shooting (gun present) | 4 | 0 | 0 | 4 | 0 | 0 |
| Negative (no gun) | 22 | 4 | 2 | 14 | 2 | 0 |
| Ambiguous role | 16 | 0 | 0 | 16 | 0 | 0 |

Gemma never confirmed a gun and never said "not supported" on a real one; it rejected 4 of 22 false alarms. It is a
weak hint for reviewers, consistent with the locked-test result (0 corroborated).

## Item handling, against manual time labels (annotator "haron", 26 dev clips)

Labels: benchmark/dev/annotations/dev_annotations_haron.csv. One annotator, so there is no agreement figure.
Matching as in the benchmark (temporal IoU >= 0.1 or start within 2 s).

| Variant | Event recall | Event precision | Clip precision | Median best tIoU |
|---|---|---|---|---|
| I0 v1 | 11/26 = 0.42 | 0.28 | 0.61 | 0.00 |
| I1 localise | 8/26 = 0.31 | 0.21 | 0.61 | 0.00 |
| **I2 dwell 4 s (chosen)** | 12/26 = 0.46 | 0.21 | 0.59 | 0.03 |
| I3 rejoin | 10/26 = 0.38 | 0.22 | 0.59 | 0.00 |
| I5 all three | 7/26 = 0.27 | 0.16 | 0.59 | 0.00 |

Decision rule (fixed before running): highest event recall with clip precision >= v1's minus 0.05 (0.56) -> **I2**.
Version 2 of the platform's item-handling rules is now exactly v1 + I2 (theft.CONFIG_V2); localise and rejoin stay as
development-only options (theft.DEV_OPTIONS), in no version.

Caveats, stated in the report:
- The gain is one clip (11 -> 12 of 26) and event precision falls (0.28 -> 0.21): more episodes, more false ones.
- The labels are wide (median 34.1 s; 8 of 26 longer than 60 s, some covering most of the clip). They mark the person's
  whole involvement rather than the moment of taking, which favours long episodes and works against localising (I1, I5).
  The localisation result is therefore inconclusive, not negative.
- Median best tIoU is near 0 for every variant: the rules rarely line up with the labelled interval.

## Status (2026-12-10)

- Fight: F6_persist2_or_contact10. Firearm: v1. Item handling: v2 = 4 s dwell.
- All settings are fixed; next is the single locked-test re-run into a new results folder.
- Regression: backend 115 passed; frontend builds.
