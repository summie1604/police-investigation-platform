# Dataset register

Every dataset used to choose, tune or evaluate a model, with its licence, its role and its split. **A dataset used
to make a choice can never be used to report the accuracy of that choice.** Clip-level SHA-256 hashes for the
UCF-Crime splits are in `benchmark/splits.csv`; development scripts refuse any clip in the test split
(`benchmark/make_splits.py`, `assert_dev`). No dataset is redistributed by this repository.

| Dataset | Source | Licence | Role | Split / size | Labels | Notes |
|---|---|---|---|---|---|---|
| UCF-Crime, test | UCF CRCV (Sultani et al., 2018) | No explicit licence; research use | **Locked test set** (fight, firearm, item handling) | 112 clips, 4.8 h (`splits.csv` `test`) | Official temporal labels, plus the project review sheet (docs/24) | Run once per release; never used for a choice. 320×240, not force footage |
| UCF-Crime, training | as above | as above | **Development**: every choice in docs/25-26 | 142 clips (`splits.csv` `dev`) | Clip category; item handling: one annotator ("haron", `benchmark/dev/annotations/`) | Item labels are wide (median 34.1 s): mark the stay, not the moment. Re-label to the moment-level instructions, with two annotators |
| Seville Mock Attack, camera 1 | Dataset authors | CC BY-NC | Development: firearm frame thresholds | Camera 1 frames | Box per weapon | |
| Seville Mock Attack, cameras 5 and 7 | as above | CC BY-NC | **Held-out**: firearm frame accuracy | Cameras 5 and 7 | Box per weapon | Never used for a choice |
| Pune street fight (1080p) | Public video download (docs/14 §1) | Unknown (third-party upload); chain of custody before download unknown | Validation of X3D-M on one real 1080p fight (docs/14) | 1 clip | Manual review (docs/14) | Not a test set: a single clip; used during fight-detector work |
| NewVis.AI `c1test` / `c2test` | Reference repository | Unknown | Test fixtures (`tests/fixtures/cam*_20s.mp4`, not committed) | 2 × 20 s | none | **Biased**: used to tune the removed vehicle rules; not evaluation data |
| Force footage | — | — | **Needed** for every accuracy claim about deployment | not yet obtained | — | Requires a data-protection impact assessment and an approved access route (roadmap Phase 2) |

## Labelling rules

- **Two annotators per clip**, working independently with the marking page (`benchmark/annotate/make_handoff.py
  --task item|fight|firearm`, or `--videos DIR` for approved force footage).
- Agreement is measured with `benchmark/annotate/agreement.py`. Labels are accepted only with
  **Cohen's κ ≥ 0.6** (is the behaviour visible?) and **interval F1 ≥ 0.7** (matching as in the benchmark).
- Clips the two annotators disagree on are listed in the agreement output and settled by a third person.
- Annotators never see detector output before they finish.

## Sample sizes needed before a claim (95% Wilson intervals)

| Claim | Minimum | Why |
|---|---|---|
| Fight recall around 0.9 | 40 positive clips | Interval about ±0.10 (today: 8 positive test clips, about ±0.25) |
| Firearm recall | 60 positive clips | Recall is low and varies with resolution; report by gun size |
| False-positive rate per capability | 200 negative clips | Interval about ±0.05 at a rate of 0.15 |
| Item-handling event recall | 60 labelled events | Interval about ±0.12 |
| Person re-identification rank-1 / mAP | 100 identities across ≥ 2 cameras | Cross-camera, the case that matters |

Until these sizes are reached on force footage, every accuracy figure is reported with its interval and labelled
with the dataset it comes from. A UCF-Crime figure is not a claim about deployment.
