# 23 · Second-stage firearm verification (Ollama, gemma4:26b)

Status: implemented 2026-12-01; **firearm only** since migration 0010 (see 0); real-model evaluation done; **not reliable enough to act on** (see 5). Nothing committed.

## 0. Scope: firearm only (2026-12-01)

The local vision model `gemma4:26b` is used for **one thing only: a second-stage check on firearm detections from the PAWS gun detector.**

| | Before | Now |
|---|---|---|
| Firearm (PAWS) detections | verified | **verified** (the only category) |
| Fight (X3D-M) incidents | verified | **never sent to Gemma.** X3D-M runs independently and queues no verification. |
| Item-handling (shoplifting) episodes | verified | **never sent to Gemma** |
| AI Detection Analyst frame descriptions (fight incidents) | optional Gemma descriptions | **off; measurements only.** The setting refuses `vision_enabled: true`. |
| Firearm and item-handling detector descriptions | optional Gemma descriptions | **off.** The settings refuse `vision_enabled: true`. |

How it is enforced:
- **Code:** fight and item-handling verification were removed from the code, not just switched off. That covers the prompts, schemas, frame selection, queueing and the API's `category` values. `CATEGORIES = ("firearm",)`.
- **Database:** migration `0010_gemma_firearm_only` reduces the verification setting to `{"firearm": …}` and turns off the three vision switches. It also cancels any fight or item-handling check still waiting.
- **Older data:** fight and item-handling checks finished before the change are **kept**, because verifications are never deleted (trigger), but they are not shown or used. The same applies to Gemma descriptions stored earlier by the analyst and detectors.
- **Why:** the evaluation in 4.2 and 4.3 found Gemma wrongly rejected a real fight (20%) and could not judge item handling at all (100% insufficient evidence).

**Evaluation clips.** The two UCF-Crime clips `Stealing058_x264.mp4` and `Shoplifting005_x264.mp4` are used **only** as gun-free inputs to the firearm evaluation (4.4). They are read from `police-model-research`, are not part of the repository, and were removed from the dev demo case DEMO/EXP-163733, where they were EV-0005 and EV-0003. That removal took out their stored files and every result derived from them, and one audit-log entry was added.

## 1. What it does

After the firearm detector raises a possible firearm, a local vision model looks at the actual frames and answers in a fixed format:

- **Outcome:** one of `corroborated`, `uncertain`, `not_supported`, `insufficient_evidence` or `verification_failed`.
- **The reasoning:** an explanation, and the frame numbers it relies on.
- **Observations:** is an object visible, does it resemble a firearm, what it is likely to be, is it consistent across frames, is it held by the person.
- **Limitations** it notes about the footage.

The result is stored next to the firearm detection and shown on **Investigation results**:
- the original detection and its score beside the check;
- the model's explanation;
- the exact frames it examined, with the cited ones marked and their real timestamps;
- history ("earlier checks kept");
- "Check again".

**It never changes the detection, its score, the review state or anything a person decided.** "Not supported" deletes nothing, and "corroborated" is labelled "not confirmation".

### Guards (in code, not left to the prompt)

- **Frames, not timestamps.** The model sees numbered frames and may cite only frame numbers; every time shown comes from our frame list. Cited frames that weren't provided are dropped and noted as a limitation. If the explanation mentions a clock time, that is noted too.
- **Fixed answer format.** The answer must match a fixed JSON schema (Ollama structured output). An invalid answer is retried once, then recorded as `verification_failed` with the raw response kept.
- **"Corroborated" is downgraded to "uncertain"** when the model:
  - cites no frame; or
  - doesn't report that the object resembles a firearm.
- **Local only.** Images go only to a local Ollama, using the same local-host guard as the AI Detection Analyst.
- **Audit.** A finished check is read-only (database trigger) and never deleted. Re-checking adds a row. Every queue, completion and failure is audit-logged.

### Frames sent

The episode's 3 stills (before / peak / after), with the person outlined in blue and the flagged object in red, plus a close-up crop of the person and object for each still where boxes exist. Full frames are 768 px and close-ups 448 px. Crops are only enlarged, never sharpened. Firearm episodes below the 0.77 display threshold are not shown, so they are not checked either (unless an investigator has reviewed them).

## 2. Model choice

- **Installed:** `gemma4:26b` is the only vision model in the local Ollama. The others are text-only: qwen2.5 7b, qwen2.5-coder 14b, llama3 8b.
- **Architecture:** Gemma 4 26B A4B is a mixture-of-experts model, 25.2B parameters total with about 3.8B active per token, 256k context, image input ([model card](https://ai.google.dev/gemma/docs/core/model_card_4)). It accepts several images per request; we send 4–8. It has **no native video input**: chronology comes from ordered, numbered stills.
- **Alternatives in the Ollama library:**
  - Gemma 4 e2b / e4b / 31b;
  - **Qwen3-VL** 2b / 4b / 8b / 30b-a3b / 32b, a family with explicit video and temporal-grounding training ([Qwen3-VL report](https://arxiv.org/pdf/2511.21631));
  - older LLaVA, Llama 3.2 Vision, MiniCPM-V and Moondream ([overview](https://www.promptquorum.com/prompt-bites/which-ollama-models-support-vision)).
- **None was downloaded:** the brief requires justification first, and the results below suggest the limiting factor is **pixels, not the model**.
- **The model is a setting.** The admin card lists only vision models installed locally.

## 3. Performance and resources (measured)

| | M4 Max GPU (dev) | CPU only, 8 threads (proxy for production) |
|---|---|---|
| 4 frames, first call (model load) | 18.4 s | 97.8 s |
| 4 frames, warm | 2.1 s (prompt cached) | 86–96 s |
| Firearm check (4 frames), median | 20.5 s | not measured; extrapolates to about 2 min |
| Firearm check on the two gun-free clips (6 frames, 320×240 source), median | 15.4 s | not measured |
| *(historical)* fight check (7 frames), median | 31.9 s | not measured |
| *(historical)* item-handling check (8 frames), median | 41.8 s | not measured |
| Ollama memory | 18.2 GB peak (unified memory) | 16.5 GB resident |

**What this means for production.** The production CPU server is an 8-core Windows machine:
- Each check would take **minutes** and use most of the cores while it runs.
- The process needs **about 17–18 GB of RAM**.
- With one check at a time, roughly **20–30 checks per hour** are possible.
- Before the 0.77 threshold, dev footage produced about 125 firearm episodes per hour from one camera.

So on CPU, verification can only be **selective**: for example, only results an investigator opens, or only shown firearm episodes. It cannot cover every detection. A GPU, or a much smaller model, changes this. Neither was tested.

### Asynchronous design and resource controls

- **Own queue.** Job type `verify_detection` runs only on a worker started with `PIP_WORKER_JOB_TYPES=verify_detection` (Compose service `worker-verify`, limited to 1 CPU). It is never on the evidence-analysis worker, so it never delays primary detection.
- **Configurable concurrency** (admin setting `max_concurrent`, default 1). It is enforced when a job is claimed, across all verification workers. Two workers with a limit of 1 → one check at a time (tested).
- **Timeout per check** (`timeout_s`, default 600). The job lease is kept alive while waiting.
- **Retries** (`max_attempts`, default 2) for an unreachable Ollama; one in-job retry for a malformed answer.
- **Duplicate prevention:**
  - a partial unique index allows only one active check per detection, model and prompt version;
  - a detection already checked isn't re-queued unless someone asks to "check again".
- **Backlog limit** (`max_backlog`, default 200): automatic checks pause when this many are waiting, and the pause is audited.
- **Self-healing:** a check whose job died elsewhere is shown as `verification_failed`, never "waiting" forever.
- **Off by default** (admin switch); dev has it on.
- **Recommended Ollama settings on CPU hosts:** `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_MAX_LOADED_MODELS=1`.

## 4. Evaluation against labelled footage

The research datasets stay in `police-model-research`. Labels come from the datasets and were fixed before running; nothing was tuned on these results. Script: `backend/evaluation/verification_eval.py`, which is now **firearm only** (`--images` for Mock Attack, `--clips` for gun-free videos). It uses the platform's own frame rendering, prompt, schema and validation, and the real local model. Raw results for 4.1–4.3: `police-model-research/runs/verify_*.json`. Sections 4.2 and 4.3 were run with the earlier fight and item-handling modes, which have since been removed; they are kept as the reason for the removal.

**Definitions:**
- **False acceptance** = a wrong detection called *corroborated*.
- **False rejection** = a real incident called *not supported*.
- **Agreement** = among decided answers only (corroborated or not supported).

### 4.1 Firearm: 60 PAWS detections from held-out Mock Attack cameras 5 and 7

There are 30 on a labelled gun and 30 on frames labelled empty.

| | Corroborated | Uncertain | Insufficient evidence | Not supported |
|---|---|---|---|---|
| Real guns (30) | **0** | 20 | 10 | **0** |
| False alarms (30) | **0** | 11 | 17 | **2** |

- False acceptance 0%, false rejection 0%; **97% uncertain or insufficient**.
- **It removes 2 of 30 PAWS false alarms (6.7%)**: both were a piece of paper. It never confirms a real gun.
- At the 0.77 display threshold the subset is 6 guns and 2 false alarms, and every answer was uncertain or insufficient.
- **Why:** CCTV guns here are a few dozen pixels, and the model consistently says the object is "small, blurry, lacks sufficient detail". That is an honest answer, but not a filter.

### 4.2 *(historical, category removed)* Fight: Pune street fight (two fights, one reviewer, docs/14) and non-fight windows

| | Corroborated | Uncertain | Insufficient evidence | Not supported |
|---|---|---|---|---|
| Fight windows (5) | **0** | 4 | 0 | **1** |
| Non-fight windows, same café (8) | 0 | 0 | 0 | 8 |
| Non-fight windows, UCF normal clips (8, repeat run) | 0 | 0 | 0 | 8 |

- False acceptance 0%; **false rejection 20%: fight B (97–105 s) was called "not supported"**.
- No real fight was corroborated. In one window the model itself said "corroborated", and the code guard downgraded it to "uncertain" because aggressive motion wasn't reported as clearly visible.
- It reliably calls calm scenes "not supported", but those are scenes X3D-M doesn't flag anyway.
- **On the dev Mock Attack clip,** X3D-M's 0.91 "fight" on an armed attack was called "not supported (people running, no contact)". That reading is arguably right, but it shows the check judges *fist-fight* evidence only.

**Repeat run, with 8 calm windows from UCF-Crime normal clips added:**
- The same 5 fight windows got the **identical outcomes**: 4 uncertain, 1 not supported (fight B). Answers repeat on the same frames, at temperature 0.
- All 16 non-fight windows were "not supported".
- Agreement on decided answers 94% (16 of 17); median 34.1 s per check on the M4 GPU.

### 4.3 *(historical, category removed)* Item handling (shoplifting check): 20 rule episodes on UCF-Crime clips

3 episodes overlap a published shoplifting interval; 17 don't (12 on shoplifting clips outside the incident, plus normal clips).

| | Corroborated | Uncertain | Insufficient evidence | Not supported |
|---|---|---|---|---|
| Overlapping real shoplifting (3) | 0 | 0 | **3** | 0 |
| Ordinary episodes (17) | 0 | 0 | **17** | 0 |

- **100% insufficient evidence.** It never separates theft from ordinary shopping.
- Its explanations do describe the activity correctly ("picking up and examining clothing", "a cashier at a checkout counter"). But it always concludes that concealment isn't visible, which at UCF resolution is true.
- As required, it never calls anything shoplifting without visible concealment.

### 4.4 Firearm: two gun-free UCF-Crime clips (Stealing058, Shoplifting005)

```
python -I evaluation/verification_eval.py --clips <Stealing058_x264.mp4> <Shoplifting005_x264.mp4> --step 1.0 --out f.json
```

- **Method:** a frame was sampled every second (232 s of 320×240 footage in total). PAWS ran in crop mode with frame score ≥ 0.40 and linked to a person, keeping the best candidate per sampled frame. Each candidate was checked with the frames 0.5 s before and after plus a close-up. The clips contain no firearm, so **every candidate is a false alarm**.
- **Model:** gemma4:26b on the M4 Max GPU.

| Clip | PAWS false alarms | Scores | Corroborated | Uncertain | Insufficient evidence | Not supported |
|---|---|---|---|---|---|---|
| Stealing058 (166 s) | 7 (at 89–115 s) | 0.42–0.51 | **0** | 0 | **7** | **0** |
| Shoplifting005 (66 s) | 0 | — | — | — | — | — |
| **Total** | **7** | | **0** | 0 | **7** | **0** |

- **No false acceptance:** Gemma never called a false alarm a firearm, and its raw answer agreed with the final one in every case, so no code guard was needed.
- **No false alarm removed:** all 7 were "insufficient evidence". The usual reason given was that the object in the red box "is small, blurry, and lacks sufficient detail to identify". Once it named "a small, bright, highly blurred area of light/reflection".
- **None reach investigators anyway:** all 7 scored below the 0.77 display threshold, so they are hidden and would not be verified in the platform. Item handling on the same clips does not involve Gemma.
- **Speed:** median 15.4 s per check; no failures.
- Consistent with 4.1: on low-resolution CCTV the check abstains rather than deciding.

## 5. Verdict

| Category | Reliable enough to use? | Why |
|---|---|---|
| **Firearm, Mock Attack (4.1)** | **No** | Abstains on 97% of detections; removes about 7% of false alarms; never confirms a real gun. It does not meaningfully reduce PAWS false positives on this footage. |
| **Firearm, gun-free clips (4.4)** | **No** | 7 of 7 false alarms "insufficient evidence": none wrongly confirmed, none removed. |
| *Fight (removed)* | **No**, and **must not suppress X3D-M incidents** | Wrongly rejected 1 of 5 real fight windows (20%) and corroborated none. Removed. |
| *Item handling (removed)* | **No** | 100% insufficient evidence; no discrimination at all. Removed. |

**No accuracy improvement is claimed.** On this footage the firearm check adds a readable description and an honest "can't tell". It has never confirmed a false alarm, but it removes too few (2 of 37 across 4.1 and 4.4) to change what investigators review.

**Recommended use if kept on:** an *assistant's note* beside each firearm detection. The check itself never changes, deletes or dismisses a detection.

**Display rule on Investigation results (user decisions, 2026-12-01):**
- **Rejected results are not listed at all.** The header counts them ("N rejected (not listed)"), and they remain in the detector tabs, reports and audit log. A rejection is always an investigator's decision; this check cannot reject anything.
- **Every other result is shown** (update 2026-12-03, user decision): fight incidents, firearm detections (at or above the 0.77 display threshold) and item-handling episodes, whatever their review state. Each card shows its state ("Awaiting review" until an investigator decides). The earlier "hidden until confirmed" rule for item handling and the "Show hidden" toggle are removed.

**Lighting is not a sign:** on detector episodes, "The scene is reasonably lit (brightness N of 255)" is no longer listed as an unmet sign or counted in "N of M signs met" (for example 3 of 4 becomes 3 of 3). A dark scene is still listed as a caveat. Display only: the stored cues, score and explanation are unchanged.

An earlier version also hid firearm detections this check had not corroborated. It was dropped the same day: the check never corroborates guns on low-resolution CCTV (0 of 30 in 4.1), so that rule hid every firearm detection, including the 16 on the Mock Attack demo clip. The check's verdict now appears only as a note on each card.

### What could change the picture (each needs its own evaluation)

- **More pixels:** native-resolution crops for firearms (today's 448 px crops of 1080p frames already contain all the pixels there are), or higher-resolution cameras.
- **A video-trained model:** Qwen3-VL 8b, a 6.1 GB download, worth one comparison run on the same sets; or Gemma 4 31b.
- **Larger, independently labelled firearm sets** at the resolution of the target cameras.
- **A GPU** if verification is meant to cover every detection.

## 6. Tests

`tests/test_verification.py` (11 tests, with a fake local Ollama) covers:
- off by default, and settings validation, including refusal of `fight` and `item_handling` categories;
- firearm frames before / peak / after plus close-ups, with the corroborated outcome and real timestamps;
- the frame endpoint;
- nothing else changing (predictions, labels, events, detections, review state);
- read-only finished rows, with kept history;
- guards against invented frames, invented times and unsupported corroboration; the removed categories have no prompt, schema or validation;
- the firearm threshold being respected (hidden episodes aren't checked), with close-up frames;
- **fight and item handling are never verified:** no request reaches the model; X3D-M incidents carry no verification; the analyst and both detectors refuse `vision_enabled: true`;
- an invalid answer twice, Ollama unreachable (retry, then failed), timeout, non-local endpoint refused, and orphaned-job self-healing;
- duplicate prevention in the database;
- automatic queueing only when switched on;
- the concurrency limit;
- partial setting updates that merge without losing other fields, including a setting stored before the change that still has fight and item-handling switches.

**Browser check, first round (2026-12-01, signed in as admin, before the firearm-only change):**
- The verification card shows: on/off; the model list (only `gemma4:26b`, the one local vision model, so "Use this model" is correctly disabled); the "ready" status; the three category switches; concurrency and timeout.
- Saving concurrency 2 and timeout 300 persisted across a reload. Unticking item handling persisted. A 5 s timeout was refused with "timeout_s must be a whole number from 30 to 3600", and the stored value was unchanged.
- **Bug found and fixed:** a quick second change could overwrite the first with stale values. The card now sends only the changed fields, and the server merges them, including per-category switches.
- **Layout fix:** two-column card grids and label lists didn't collapse on narrow screens, which cut the card off at 320 px. Nothing overflows now.
- Settings were restored afterwards: on, gemma4:26b, all categories (then three; firearm only since 0010), 1 at once, 600 s.

**Browser check, second round (2026-12-01, after the firearm-only change; signed in as investigator, then admin):**
- **Investigation results (EV-0001, Mock Attack):**
  - the summary's visual-check tally counts firearm detections only (16);
  - the only shown result is the X3D-M fight incident at 2:14, which has **no** visual-check panel;
  - with "Show hidden (16)" (under the earlier rule, see 5), all 16 firearm detections carry the firearm panel: 10 uncertain, 4 insufficient evidence, 1 not supported, 1 failed. The panel shows the original detection beside the check, the explanation, "Show the 4 frames it examined" and "Check again".
- **Fight detection tab:** no Gemma or visual-check text anywhere; the analyst line reads "Measurements only".
- **Experimental detections tab:** no Gemma descriptions are shown.
- **Admin:**
  - the card is titled "Second-stage firearm verification" and has a single "Firearm (PAWS detector, experimental)" switch;
  - unticking it saved `{"firearm": false}`, and re-ticking saved `{"firearm": true}`;
  - the analyst, firearm and item-handling cards say "Local vision model: not used" and have no vision buttons.
- **Demo case:** DEMO/EXP-163733 now holds 4 items (EV-0001, EV-0002, EV-0004, EV-0006).

## 7. Roadmap (docs/22) unchanged

- **X3D-M:** cropping and small people.
- **Firearms:** false positives and alternative models.
- **Shoplifting:** experimental; temporal interaction pipeline.
- **YOLO11 / D-FINE** benchmark.
- **OC-SORT / BoT-SORT** benchmark.
- **OSNet** Re-ID.
- **Loitering:** zones.
- **Running:** investigate the failed evaluation first.
- **Falls:** RTMPose.
- **Vehicle break-in and the altercation rule:** stay removed.
