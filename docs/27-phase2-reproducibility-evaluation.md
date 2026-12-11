# 27. Roadmap Phase 2: forensic reproducibility and the evaluation framework

## What a result now depends on

A displayed result is reproducible from the run's own record. A later change to a setting does not change it.

| What | Where it is frozen | Before Phase 2 |
|---|---|---|
| Fight corroboration rule | `x3d_runs.corroboration.rule`, set when the run is created (migration 0011) | read from the current setting on every view |
| Fight corroboration measurements | `x3d_runs.corroboration.incidents`, frozen once both the fight run and detection/tracking have finished (`fight.freeze_corroboration`) | recomputed from all person positions on every view |
| Firearm display threshold | `detector_runs.stats.display_threshold_at_run` (already recorded), now also used by the view and by verification (`detectors.run_threshold`) | current setting |
| Code version | `jobs.result.code_version` on every finished job; the image build passes `GIT_SHA` | not recorded |
| Report versions | already immutable snapshots; now also print the audit chain head at generation | unchanged |

To apply a new rule or threshold to earlier footage, run the detector again. The new run records the new setting,
and the earlier run stays as it was.

**Legacy runs.** Runs created before migration 0011 got the rule in force at migration time, marked `backfilled`.
Their measurements are frozen by `python -m scripts.freeze_corroboration`. The firearm view falls back to the current
threshold only for runs that never recorded one, and says so (`display_threshold_source: "current_setting"`).

Freezing the measurements also removes the per-request scan of every person position, so the 3-second polling of the
results page no longer repeats that work.

## Operations

- `GET /api/health` (anonymous): `ok`, or 503 `schema_out_of_date` when the database migration does not match the
  code. No version details are exposed.
- `GET /api/version` (signed in): the code version this process runs, when it started, and the database revision.
  A process left running on old code shows here. That was the cause of the 500 errors during docs/25 work.
- **Audit anchors.** The standard worker appends the chain head to `PIP_AUDIT_ANCHOR_PATH` every 15 minutes, on
  storage outside the database. `POST /api/audit/verify` checks the chain and every anchor. A consistent rewrite of
  the whole chain is now detected (docs/03 §6).

## Evaluation framework

- `docs/datasets.md`: every dataset with its licence, role and split, and the sample sizes needed before a claim.
- `benchmark/annotate/make_handoff.py --task item|fight|firearm` or `--videos DIR`: one offline marking package per
  category. Item instructions now ask for the **moment** of taking, not the whole stay.
- `benchmark/annotate/agreement.py`: Cohen's κ for "is the behaviour visible?" and interval F1 between two
  annotators, plus interval-length checks and the clips to adjudicate. Acceptance requires κ ≥ 0.6 and F1 ≥ 0.7.
- CI (`.github/workflows/ci.yml`) runs:
  - the backend tests;
  - the frontend type-check and build;
  - a Compose validation.

  The test videos and weights are not committed, so 64 of 129 tests are skipped in CI with the reason shown. The
  full suite and the AI benchmark run locally before a release.

## Not done in Phase 2, and why

- **Force footage and two-annotator labels.** These need your data-protection approval and people. The tooling is ready.
- **TypeScript types generated from OpenAPI.** Deferred: most endpoints return untyped dicts, so generated types
  would add little until response models are declared. The drift risk remains.
- **Benchmark in CI.** Needs models and videos that cannot be in the repository. The benchmark and
  `deploy/smoke_test.sh` stay release gates run on a machine that has them.
- **CI not yet seen running.** It becomes verifiable on the first push.

## Tests

129 backend tests pass with the media present, and 65 pass with 64 skipped without it. New tests cover:
- a frozen rule surviving a setting change;
- idempotent freezing;
- the firearm view using its run's threshold;
- schema-aware health and the version endpoint;
- the job code version;
- anchors detecting a rewritten or truncated chain;
- scheduled anchoring on the standard worker only.
