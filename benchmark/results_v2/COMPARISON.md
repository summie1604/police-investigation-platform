# Locked test set: v1 (benchmark/results, unchanged) vs v2 (this folder)

Same 112 clips, same machine, single final run (case BENCH-V2/2026-12, 2026-12-10). Settings chosen on the development
set only (benchmark/dev/RESULTS.md): fight corroboration F6_persist2_or_contact10, firearm v1 unchanged, item handling
v2 = 4 s minimum stay. Scored with benchmark/score.py --results benchmark/results_v2.

Reproducibility check: the parts that did not change give identical numbers (X3D-M model level, firearm, timing).

| Capability | Measure | v1 | v2 | Acceptance target (docs/25 §4) | Met? |
|---|---|---|---|---|---|
| Fight | clip recall | 8/8 | 8/8 | keep 8/8 | yes |
| Fight | event recall | 8/9 | 8/9 | keep >= 8/9 | yes |
| Fight | negative-clip FPR (listed) | 22/69 = 0.32 | 14/69 = 0.20 | <= 0.15 | no |
| Fight | false alarms per hour (listed) | 10.5 | 6.6 | <= 5 | no |
| Fight | clip precision | 0.27 | 0.36 | – | – |
| Firearm | displayed shooting clips | 2/23 | 2/23 | >= 5/23 | no (unchanged by design) |
| Item handling | clip precision | 0.75 | 0.69 (20 of 29) | keep >= 0.70 | no, by 1 clip |
| Item handling | clip recall | 15/26 = 0.58 | 20/26 = 0.77 | – | – |
| Item handling | event recall | 5/32 = 0.16 | 11/32 = 0.34 | >= 0.35 | no, by under 1 event |
| Item handling | median temporal IoU (matched) | 0.33 | 0.33 | >= 0.40 | no |
| Item handling | false alarms per hour | 7.5 | 13.3 | – | worse |
| Pipeline | processing speed | 2.88x real time | 2.87x real time | – | same |

Fight incidents not listed by the filter remain in the Fight tab with their measurements; nothing was deleted.
The X3D-M model output itself is identical in v1 and v2 (38 false incidents at model level); only what is listed changed.
