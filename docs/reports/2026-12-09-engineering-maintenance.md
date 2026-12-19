# GODEYE AI - Engineering maintenance and validation

**Date:** December 9, 2026 (follow-up verification: December 19, 2026)

**Project directory:** `C:\Users\Alien\Projects\SkyWatch-AI`

**Repository:** `NAK-Kiet/GodEye-AI` (private)

**Scope:** README architecture rendering, offline recognition assessment, dashboard review,
Factory-AIoT connectivity review, regression testing, and documentation.

## December 19 follow-up verification

This follow-up is documentation/evaluation-only. No detection, tracking, lock-on, targeting,
streaming, MQTT, firmware, credential, or dependency changes were made.

- **Baseline:** local `main` and `origin/main` both at `44f05b8` (`Add drone-full-s PyTorch weights (LFS)`). No Python/FFmpeg/cloudflared processes were running and no relevant ports were listening. The webcam, publisher, and tunnel were not restarted.
- **Verification:** `python -m unittest discover` passed (44 tests). `py_compile` passed for 26 tracked Python files plus `training/size_stratified.py`. Tracked JavaScript passed `node --check`. `git diff --check` passed.
- **Dataset validation (fresh):** `prepare_data.validate(training/data_split_full)` reported train `17328` images / `17988` boxes, val `2166` / `2220`, test `2166` / `2256`; `invalid=0`, `empty_labels=0`, `images_without_label=0` for all splits. The tracked `training/dataset_report.json` is stale/misleading (it reports train/val as 0 and 21,660 images under test) and should not be used as evidence.
- **Size-stratified offline evaluation (new, local artifact):** `runtime/size-stratified-2026-12-18.json` (ignored) used `models/drone-yolo11n-finetuned-640.onnx`, threshold 0.25, match IoU 0.50, duplicate IoU 0.30, and the same 613 leakage-filtered excluded stems as the December 9 clean report (1,553 images, 1,628 GT boxes). Recall by GT box size:

  | GT size (smaller side) | Recall | Mean IoU | Matched / GT |
  | --- | ---: | ---: | ---: |
  | `<8px` | 68.75% | 0.706 | 11/16 |
  | `8-16px` | 87.80% | 0.748 | 72/82 |
  | `16-32px` | 88.10% | 0.781 | 185/210 |
  | `32-64px` | 95.22% | 0.806 | 259/272 |
  | `64-128px` | 94.46% | 0.814 | 273/289 |
  | `>=128px` | 94.60% | 0.851 | 718/759 |

  Overall matched 1,518/1,628. This complements the aggregate December 9 benchmark and does not measure live lock accuracy. Its false-positive counting differs from the aggregate report.
- **Annotation flag:** `test-000367` contains two near-identical labels (IoU 0.9591, both nearly full-frame). Visual confirmation was not possible in this environment; human review is still required.
- **Dashboard memory check:** a 165-second headless Chrome fixture run measured used JS heap 806,280 -> 848,146 bytes (+41,866), final publisher `LOCAL MODE`, 0 console errors. This is a limited local UI check, not a real-browser or endurance soak.
- **Licensing/provenance:** `training/README.md` references `training/data_download/license_ledger.json`, but the ledger is missing/untracked. Source-by-source redistribution rights for imagery and derived weights remain unverified.

## Reliability follow-up

### Baseline and findings

The follow-up started with a clean `main` at `3998794`, matching
`https://github.com/NAK-Kiet/GodEye-AI.git`. The existing architecture, responsive layout,
replay, simulated radar, and telemetry recovery were already in place.

| Issue | Finding or fix |
| --- | --- |
| Dashboard camera and publisher state | The camera was labeled `CONNECTING` while it was already supplying frames. It now reports local camera availability independently. The publishing row distinguishes connecting from reconnecting and prioritizes stale status over an old publishing error. |
| Preview races | A response already in flight could still be displayed after the preview became inactive. The browser now rechecks activity after fetching the image and clears the obsolete source when hiding the preview. |
| Recognition presentation | Current and historical entries are labeled `CANDIDATE`. Confidence and estimated range/bearing remain unverified, and `LOCKED` is a tracker state. Saved snapshots establish false locks, but cannot establish which tracker transition produced them. |
| Webcam endurance | The historical capture remained near 24 FPS while the one-frame input queue dropped 8,637 frames. This establishes encoder-input backpressure; it does not identify the downstream component that caused it. |

### Offline evidence and dataset integrity

The existing labeled benchmark is retained for comparison. At confidence 0.25 it measured
0.9183 precision, 0.9324 recall, 0.9253 F1, and 0.8219 mean matched IoU on 1,553 images.
There were 135 unmatched predictions, including 35 duplicates. On the 2,216 static negative
controls, 84 images (3.79%) produced at least one prediction. Section 4 gives the other
thresholds and example failures. None of these figures measures live lock accuracy.

The independent structural audit decoded 21,660 images and checked 22,464 labels across train,
validation and test. It found no missing pairs, unreadable files, malformed rows, duplicate
image stems, out-of-frame boxes, or SHA-256-identical images. One near-duplicate annotation
pair (IoU 0.9591) in `test-000367` is part of the filtered benchmark and needs human review.
The unfiltered test split also contains 521 boxes with a side under 32 pixels and 70 covering
at least 90% of their images. These are inspection flags, not established annotation errors.
All 613 perceptual-hash exclusions resolved to test images. Exact hashing does not disprove
the earlier near-duplicate findings or establish flight-level independence. A structural pass
cannot validate that every object is correctly labeled and every bounding box is complete.

`training/README.md` documents a CC BY-NC 4.0 source and an attribution requirement. The
referenced local license ledger was absent; source-by-source redistribution rights for
imagery and derived weights remain unverified. The audit JSON and source imagery are local.

### Connectivity and streaming

The workspace had no publishing or MQTT credential and no `.env`. Both configured Factory-AIoT
hostnames resolved, and the public dashboard shell returned HTTP 200. Anonymous player requests
were checked separately:

| Feed | Configured path | Anonymous player | Remote publisher and signed-in playback |
| --- | --- | --- | --- |
| Ordinary webcam | `factory.io/Kaine/esp32_object_detechtion` | HTTP 401 | Unverified |
| Simulated radar | `factory.io/Kaine/skywatch_simulated_radar` | HTTP 401 | Unverified |

The 401s came from the anonymous **player** requests. They cannot explain the reported widget
status or establish an RTSP `ANNOUNCE` rejection. The synthetic RTSP Basic credential round trip
passed, and a separate loopback RTSP receiver decoded 60 frames. Live Cloudflare tunnel behavior,
authenticated playback, recovery, and remote publishing latency remain unverified.

The local webcam and simulated radar smoke test passed with no reported errors or queue drops.
The 30-minute concurrent encoder-to-null run is pending. This isolates capture and encoding
from transport and ingest; remote publishing latency is outside its scope.

For comparison, December 8's authenticated run measured 19.195 webcam encoder FPS overall
and 15.002 simulated radar FPS. Webcam process CPU was 0.552 cores mean / 1.337 peak, with
224.693 MiB mean / 261.824 MiB peak aggregate RSS. Radar measured 0.077 / 0.212 cores and
123.626 / 134.355 MiB. These are historical publisher-tree measurements, not browser or
current-run measurements.

### Verification, security, and synchronization

- All 39 Python regressions passed. All 26 Python files compiled and tracked JavaScript passed
  syntax checks. Headless Chrome passed seven-width, dashboard outage and recovery, reconnecting, stale, publish error,
  standby, replay, and simulated radar checks. Extended browser memory and other browser
  engines were not measured.
- The local dashboard binds to loopback. The credential-pattern review found no matching
  committed values. `.gitignore` now also excludes root-level `/runs/`; checks covered `.env`,
  runtime snapshots, datasets, and model files. FFmpeg still receives the RTSP URL in process
  arguments, which remain visible to sufficiently privileged local inspection. No credential
  exposure was confirmed or rotation performed. Tracked PNGs had no EXIF entries.
- The authenticated GitHub README API returned the architecture image tag and PNG fallback
  link. Both hosted asset blob IDs matched the local baseline commit. The current baseline
  is synchronized; follow-up changes are uncommitted pending approval.

Proposed changes for review:

| Commit | Files |
| --- | --- |
| Ordinary maintenance | `.gitignore`, `web/app.js`, `test_skywatch.py`, `training/annotation_audit.py` |
| Documentation | `VALIDATION.md`, `docs/reports/2026-12-09-engineering-maintenance.md` |

The radar path regression covers simulated output; no simulation implementation change is
proposed. The test fixture edits, endurance harness, samples, and audit JSON remain under the
ignored `runtime/` tree.

Next: after the isolated run, compare the encoder and input queue across the 21m40s boundary.
For a signed-in remote run, correlate per-feed encoder progress with tunnel and ingest
observations and authorized-player statistics on the same clock. Separately review the flagged
label pair, track dataset provenance, and obtain a flight-disjoint holdout before making new
accuracy claims.

## Earlier architecture and evaluation pass

This pass did not recreate the project or discard previous work. Detection, tracking, lock-on,
streaming, Factory-AIoT paths, MQTT configuration, firmware, credentials, and dependencies were not
modified.

---

## 1. Executive summary

- The README Mermaid block was replaced with a self-contained static SVG and a PNG fallback. GitHub's
  authenticated Markdown renderer now emits the image tag, and both assets are present on `main`.
- The shipped 640 ONNX detector was re-evaluated on the leakage-filtered held-out split and on 2,216
  leakage-free negative controls. The December 8 clean-control figures reproduced exactly:
  precision 0.918, recall 0.932, F1 0.925 at confidence 0.25, and 3.79% of negative images fired.
- Today's saved live snapshots confirm background, hair, duplicate-box, and low-confidence lock
  failures. The dashboard now states that `LOCKED` means tracker confirmation, not a certified
  object.
- Factory-AIoT configuration matches the confirmed account details, and a synthetic RTSP Basic
  `ANNOUNCE` round trip passed. Today's workspace had no credentials and no publisher running, so the
  external **Camera is offline** state could not be reproduced or attributed to authentication.
- The previously reported ~21m40s webcam endurance failure is a throughput/queue bottleneck, not an
  authentication relapse.
- All 36 offline regressions, Python compilation, JavaScript syntax checks, headless responsive UI
  checks, and `git diff --check` passed.

---

## 2. Confirmed root causes and findings

| Finding | Status | Evidence |
| --- | --- | --- |
| GitHub could not render the Mermaid architecture block | Symptom confirmed; parser-level root cause not confirmed | GitHub showed **Unable to render rich display** while the block parsed locally. Renderer-version lag or a rejected label character are plausible, not proven. |
| Live pipeline locks background regions and hair | Confirmed by saved snapshots | Three reviewed snapshots show 34-58% locks on background equipment and another person's hair. |
| One physical drone produced multiple locks | Confirmed by saved snapshot | `lock-20261209T031226-99.jpg` shows three simultaneous locks: drone 55%, arm/propeller 34%, hair/head 34%. |
| Low-confidence candidates are presented as locked | Confirmed by saved snapshots | The HUD displayed `LOCKED` on candidates at 34% and 45%. Snapshots do not identify the tracker transition. |
| Exported model still fires on confusers | Confirmed by offline evaluation | Airplane 23.3%, bird 12.1%, frisbee 13.9%, kite 14.9% image fire rate at 0.25 on the small clean confuser subsets. |
| `vision.json` transient-read race | Mitigated; original Windows failure mode unconfirmed | Prior retry/cache/dedup regression remains in place; this pass did not change it. |
| Remote webcam endurance degradation | Confirmed encoder-input backpressure; downstream cause unresolved | December 8: 23.99 FPS until 21m40s, then 6.74 FPS; local capture stayed ~24 FPS; 8,637 queue drops; no new 401. |
| Today's Factory-AIoT widgets show Camera is offline | Not reproducible from this workspace | No credentials in the environment, no `.env`, no publisher, FFmpeg, cloudflared, or tunnel process, and no listener on 18554/18555. |

The offline metrics measure model behavior against annotations. The confidence value is the model's
own score, not a calibrated probability and not evidence that a live lock is a real drone.

---

## 3. Completed fixes

### 3.1 Static architecture diagram

- Added `docs/architecture.svg` (1280x800) with three independent lanes: ordinary webcam streaming,
  offline computer vision research, and independent simulation. It also shows the two separate
  Factory-AIoT RTSP paths and the local dashboard relationship.
- Added `docs/architecture.png` (2560x1600, 2x render) as a fallback.
- Replaced the failing README Mermaid block with the SVG and a link to the PNG.
- The SVG has its own navy canvas and light text, so its contrast does not depend on the GitHub page
  theme. It contains no external fonts, images, or scripts.
- The diagram explicitly labels simulation-only outputs, unverified recognition estimates, and
  environment-only credentials.

Mermaid compatibility notes: GitHub's renderer can lag the syntax accepted by local tools, and
special characters in node labels are a common parser failure source. The exact cause of this block's
failure was not confirmed, so the static asset removes the dependency rather than asserting a fix.

### 3.2 Dashboard wording and separation

- Renamed the camera stat **STREAM** to **PUBLISHING**.
- Added: *"This row reports the local publisher. Factory-AIoT player status is an external service and
  is not inferred from the local camera."*
- Expanded the recognition-history note: *"LOCKED means the tracker held a candidate across frames,
  not that the object is certified."*
- Regenerated the desktop, mobile, radar, and HUD captures. All retain the **SIMULATION PREVIEW** mark
  or **SIMULATION** badge.

### 3.3 Evaluation tooling and documentation

- Re-ran the existing `training/recognition_report.py`; no detector, tracker, or streaming code was
  changed.
- Produced a local failure montage and a local example index under `runtime/`. These are not committed
  because the images come from third-party datasets and contain people.
- Added the December 9 record to `VALIDATION.md` and updated the README measurements.

---

## 4. Offline recognition evaluation results

### 4.1 Protocol

- Model: `models/drone-yolo11n-finetuned-640.onnx`, input 640.
- Model-only pass: the same letterbox and ONNX inference as the live code, then plain NMS at IoU 0.70.
- Live-pipeline pass: box fusion, NMS, and the shipped detection gate. ROI zoom is motion-gated, and
  no ROIs were supplied for static controls.
- Matching: greedy at IoU 0.50. An extra box overlapping an already matched truth at IoU >= 0.30 is a
  duplicate. Boxes on positive images that match no truth are extra false positives.
- Positives: `training/data_split_full` test split after excluding 613 of 2,166 stems (28.3%) with a
  perceptual-hash neighbour in train or validation. 1,553 images and 1,628 ground-truth drones remain.
- Negatives: 2,216 leakage-free controls in `runtime/clean-negatives`: 1,901 unused COCO val2017
  images plus 315 confuser scenes/crops whose source image was unused (airplane 86, bird 99, frisbee
  36, kite 94). The 414 model-mined hard negatives were excluded as selection-biased.

### 4.2 Drone positives

| Confidence | Precision | Recall | F1 | Mean IoU | Median IoU | IoU >= 0.75 | Extra boxes | Duplicates/image | Images with duplicate |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.12 | 0.855 | 0.940 | 0.896 | 0.821 | 0.842 | 77.4% | 260 | 0.072 | 6.6% |
| 0.25 | 0.918 | 0.932 | 0.925 | 0.822 | 0.842 | 77.7% | 135 | 0.023 | 2.1% |
| 0.50 | 0.967 | 0.889 | 0.926 | 0.828 | 0.846 | 80.2% | 50 | 0.002 | 0.2% |

### 4.3 Negative controls

| Confidence | Model-only images fired | Model-only rate | Pipeline images fired | Pipeline rate | Pipeline boxes/image |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0.12 | 135 / 2,216 | 6.09% | 135 / 2,216 | 6.09% | 0.064 |
| 0.25 | 84 / 2,216 | 3.79% | 84 / 2,216 | 3.79% | 0.040 |
| 0.50 | 48 / 2,216 | 2.17% | 48 / 2,216 | 2.17% | 0.022 |

At confidence 0.25 by category:

| Control group | Images | Fired | Rate |
| --- | ---: | ---: | ---: |
| Clean COCO val2017 | 1,901 | 33 | 1.74% |
| Airplane confuser | 86 | 20 | 23.26% |
| Bird confuser | 99 | 12 | 12.12% |
| Frisbee confuser | 36 | 5 | 13.89% |
| Kite confuser | 94 | 14 | 14.89% |

The clean COCO rate is the best available generalization estimate. The confuser subsets are small and
selection-biased toward hard cases, so their percentages have wide uncertainty and must not be pooled
with the COCO rate. The model is stable: the December 9 run reproduced the December 8 clean figures
exactly.

### 4.4 Representative failures

| Example | Observation |
| --- | --- |
| Clean COCO background with an airplane | False positive at 0.914 |
| Airplane confuser crop | False positive at 0.919 |
| Bird confuser crop | False positive at 0.871 |
| Kite confuser (flag kite) | False positive at 0.706 |
| Frisbee scene with people | False positive at 0.730 |
| `test-000245.jpg` | Two ground-truth drones; three extra boxes on one drone |
| `test-000776.jpg` | Six ground-truth drones; one drone unmatched |
| `test-000845.jpg` | Matched drone at the 0.12 floor, below the 0.25 display tier |
| `test-000422.jpg` | Matched box at IoU 0.50, a loose localization at the match boundary |

Local artifacts: `runtime/recognition-report-2026-12-09-clean.json`,
`runtime/recognition-failures.png`, and `runtime/recognition-failures-2026-12-09.json`. They are not
committed because of dataset licensing and privacy.

### 4.5 Live snapshot review

The 10:11-10:15 webcam session saved 60 lock snapshots. Three directly confirm the reported failures:

| Snapshot | Observed |
| --- | --- |
| `lock-20261209T031505-217.jpg` | 45% lock on background equipment; 165x179 box at the left frame edge; estimated range 1.9 m |
| `lock-20261209T031406-179.jpg` | 58% lock on background equipment and a chair |
| `lock-20261209T031226-99.jpg` | One physical drone held up, but three locks: drone 55%, arm/propeller 34%, another person's hair/head 34% |

The snapshots contain people and remain local-only under `runtime/detections`. They show tracker
status and the associated confidence, but do not identify the transition that produced the status.

### 4.6 Leakage and licensing limits

- The leakage exclusion is image-level. Same-flight or near-time frame correlation can remain.
- The positive split is not flight-separated, so performance on unseen environments is not
  established.
- COCO and confuser imagery is third-party material. Redistribution and model-training rights have not
  been fully reviewed. No dataset image is committed in this pass.
- The negative controls measure images, not continuous live video. A per-image false-positive rate
  does not translate directly to a lock rate over time.

No claim is made that live recognition accuracy improved. The live performance and sustained
false-lock rate remain unverified.

---

## 5. Dashboard improvements

- Responsive layouts were rechecked at 320, 430, 560, 900, 980, 981, and 1440 px with no overflow,
  clipping, overlap, or browser console errors.
- Local publisher state is now labeled **PUBLISHING** and is explicitly separated from Factory-AIoT
  player status.
- Recognition history keeps UTC timestamps, model confidence, and estimated range/bearing marked
  unverified, and now defines `LOCKED` as tracker confirmation.
- Empty, loading, buffering, stale, and offline states remain explicit.
- Replay controls remain clear of the simulation badge; the simulated radar remains paused/resumable
  and independent of live recognition.
- Updated captures: `docs/screenshots/dashboard-desktop.png`,
  `docs/screenshots/dashboard-mobile.png`, `docs/screenshots/radar-simulated.png`, and
  `docs/screenshots/hud-render-check.png`.

---

## 6. Factory-AIoT connectivity results

### 6.1 Configuration verification

| Item | Confirmed value | Repository state |
| --- | --- | --- |
| RTSP host | `iot-rtsp.kh-drdc.com` | `camera.py` matches |
| Ordinary path | `factory.io/Kaine/esp32_object_detechtion` | Preserved exactly, including the `detechtion` spelling |
| Simulated radar path | `factory.io/Kaine/skywatch_simulated_radar` | Default in `run-all.ps1`; validated as a separate topic |
| RTSP username | `Kaine` | Default with optional `SKYWATCH_RTSP_USERNAME` override |
| RTSP password | Same as the MQTT client password | Read only from `SKYWATCH_RTSP_PASSWORD`, popped from the environment, masked when prompted |
| MQTT broker | `wss://iot-mqtt-broker.kh-drdc.com/` | Client uses TLS and port 443 |

Username and password are percent-encoded with `quote(..., safe='')`. The path is quoted with
`safe='/'`. A synthetic loopback RTSP Basic `ANNOUNCE` round trip using a password containing
`@ : / ? # % + &` and a space passed. No credential is written to source, logs, screenshots, or
documentation.

### 6.2 Today's offline widgets

The workspace had no RTSP or MQTT password in the environment, no `.env` or `.env.local`, no
publisher, FFmpeg, cloudflared, or tunnel process, and no listener on 18554 or 18555. The local
dashboard therefore showed `LOCAL MODE`. No remote publish was attempted, so the Factory-AIoT
**Camera is offline** message cannot be attributed to authentication or publishing from this state.
Verifying the hosted widgets requires the operator's credentials and access to the external player or
server logs.

### 6.3 Failure classes

| Class | Signal |
| --- | --- |
| Local mode | `status: local recognition`, no remote publisher; offline widgets are expected |
| Authentication failure | `ANNOUNCE 401 Unauthorized` or a publisher error mentioning 401 |
| Publishing failure | `publish_error`, stalled encoder frame counter, rising queue drops, or a tunnel exit |
| Playback failure | Advancing publisher and encoder but a widget or browser that cannot decode |

The prior 401 on December 8 recovered without a code change and its root cause remains unconfirmed.
Today's evidence does not show an authentication relapse.

### 6.4 Endurance correlation

The reported failure after about 21 minutes 40 seconds matches the December 8 30-minute run:

- Start 15:19:15 ICT; publishing averaged 23.99 FPS until 15:40:55 ICT.
- After 21m40s, the remainder averaged 6.74 FPS.
- Local capture stayed near 24 FPS; the dashboard still showed `STREAM ONLINE`.
- 8,637 frames were dropped in the queue feeding FFmpeg; no new 401 appeared.

These observations locate backpressure at the queue feeding the encoder. Encoder, tunnel, network,
and ingest are potential downstream causes; the run did not isolate them.

---

## 7. GitHub README rendering verification

- The repository is private, so an unauthenticated fetch returns 404 by design.
- Authenticated `gh api repos/NAK-Kiet/GodEye-AI/readme -H "Accept: application/vnd.github.html+json"`
  rendered the README with
  `<img src="docs/architecture.svg" alt="GODEYE AI system architecture" ...>` and no Mermaid error.
- The contents API confirms both assets on `main`: `docs/architecture.svg` (12,280 bytes) and
  `docs/architecture.png` (279,204 bytes).
- Local validation: the SVG parses as XML with 80 text nodes, the PNG is 2560x1600, and both render
  correctly with Chrome at 2x.
- The SVG is self-contained with its own background, so it does not depend on GitHub light or dark
  theme colors.

---

## 8. Regression results

| Check | Result |
| --- | --- |
| `python -B -m unittest discover` | 36 tests, OK, 2.5 s |
| `python -m py_compile vision.py dashboard.py test_skywatch.py` | Passed |
| `node --check web/app.js` | Passed |
| `node --check web/radar.js` | Passed |
| Headless Chrome seven-width, bench, radar, replay, standby, startup | Passed |
| `git diff --check` | Passed |

The UI checks used an isolated loopback fixture with synthetic camera frames and event history. The
physical webcam and hosted Factory-AIoT playback were outside this run.

---

## 9. Modified files and proposed commits

Modified or added:

| File | Change |
| --- | --- |
| `README.md` | Static architecture image, December 9 measurement note, repository layout |
| `VALIDATION.md` | December 9 maintenance, evaluation, live snapshot, and connectivity record |
| `web/index.html` | `PUBLISHING` label, external-player note, `LOCKED` clarification |
| `docs/architecture.svg` | New static architecture diagram |
| `docs/architecture.png` | New PNG fallback |
| `docs/screenshots/dashboard-desktop.png` | Regenerated |
| `docs/screenshots/dashboard-mobile.png` | Regenerated |
| `docs/screenshots/radar-simulated.png` | Regenerated |
| `docs/screenshots/hud-render-check.png` | Regenerated |
| `docs/reports/2026-12-09-engineering-maintenance.md` | This report |

Commit sequence:

1. `9372ccf` - Fix README architecture rendering and clarify local publishing status (pushed).
2. `c818fb0` - Record December 9 evaluation and tighten locked-status wording (pushed).

A documentation-only follow-up records this final state. After synchronization, local `main` and
`origin/main` matched and the working tree was clean. GitHub rejected the first pack with an
`inflate returned -3` error; an immediate retry succeeded without changing the content commit.

No Python, JavaScript runtime logic, firmware, MQTT, or dependency file is in the change set.

---

## 10. Remaining issues

- Live recognition accuracy, sustained latency, and false-lock rate remain unverified. The saved
  snapshots show real false locks on background and hair.
- The exported model still fires on airplanes, birds, frisbees, and kites; 1.74% is the clean COCO
  image rate at 0.25, but the video-level lock rate is unknown.
- Remote webcam endurance fails after roughly 21 minutes. The queue/encoder bottleneck is unresolved.
- The December 8 RTSP `401` root cause remains unconfirmed.
- Today's Factory-AIoT **Camera is offline** state cannot be diagnosed without the operator's
  credentials and external server or player logs.
- The Mermaid parser incompatibility was not confirmed; the static SVG removes the dependency.
- Dataset licensing and flight-level independence remain open.
- The 414 model-mined hard negatives were excluded from today's clean rate and still need a separate
  selection-biased review.
