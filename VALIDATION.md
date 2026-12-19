# GODEYE AI validation

## Follow-up verification — December 19, 2026

- Baseline: local `main` and `origin/main` both at `44f05b8` (`Add drone-full-s PyTorch weights (LFS)`). No detection, tracking, lock-on, targeting, streaming, MQTT, firmware, credential, or dependency changes were made in this follow-up.
- Verification: `python -m unittest discover` passed (**44 tests**). `py_compile` passed for 26 tracked Python files plus `training/size_stratified.py`. Tracked JavaScript passed `node --check`. `git diff --check` passed.
- Dataset validation (fresh, local, `training/data_split_full`): train `17328` images / `17988` boxes, val `2166` / `2220`, test `2166` / `2256`; `invalid=0`, `empty_labels=0`, `images_without_label=0` for all splits. The tracked `training/dataset_report.json` is stale/misleading (it reports train/val as 0 and all 21,660 images under test) and should not be used as evidence.
- Size-stratified offline evaluation (new, evaluation-only; `models/drone-yolo11n-finetuned-640.onnx`, threshold 0.25, match IoU 0.50, 613 leakage-filtered excluded stems, 1,553 images / 1,628 GT boxes): `<8px` 68.75% recall (11/16, mean IoU 0.706), `8-16px` 87.80% (72/82, 0.748), `16-32px` 88.10% (185/210, 0.781), `32-64px` 95.22% (259/272, 0.806), `64-128px` 94.46% (273/289, 0.814), `>=128px` 94.60% (718/759, 0.851). Overall matched 1,518/1,628. This complements the aggregate December 9 benchmark; it does not measure live lock accuracy. Its false-positive counting differs from the aggregate report.
- Annotation flag: `test-000367` contains two near-identical labels (IoU 0.9591, both nearly full-frame). Visual confirmation was not possible in this environment; human review is still required.
- Dashboard check: a 165-second headless Chrome fixture run showed used JS heap 806,280 -> 848,146 bytes (+41,866), final publisher `LOCAL MODE`, 0 console errors. This is a limited local UI check, not a real-browser or endurance soak.
- Licensing/provenance: `training/README.md` references `training/data_download/license_ledger.json`, but the ledger is missing/untracked. Source-by-source redistribution rights for imagery and derived weights remain unverified.

## Reliability follow-up — December 9, 2026

- The dashboard now separates an available local camera from a connecting or reconnecting
  publisher, shows stale telemetry ahead of an old publishing error, and labels recognition
  output as candidates. An in-flight preview response is discarded if the preview becomes
  inactive, and the previous image URL is released.
- Chrome checks passed at seven widths and covered dashboard outage and recovery, reconnecting, stale, publishing error,
  replay seeking, buffering and missing media, simulated radar, and startup placeholders.
  All 39 Python regressions passed, including newest-frame queue behavior, distinct radar
  path validation, and release of the exclusive process lock on exception. The standalone
  loopback RTSP test decoded 60 frames; the synthetic Basic authentication challenge passed.
- A structural audit decoded 21,660 images and checked 22,464 boxes across train, validation,
  and test. It found no exact image duplicates, missing pairs, unreadable images, malformed
  rows, or out-of-frame boxes. It found one near-duplicate annotation pair (IoU 0.9591) in
  `test-000367`, which is in the filtered benchmark. Human review of label completeness and
  source-by-source licensing is still open.
- Both hosted player paths independently returned HTTP 401 to anonymous requests, while the
  dashboard URL returned 200. This tests reachability and playback access control; remote
  publishing and signed-in playback were not exercised.

[Follow-up evidence and outstanding checks](docs/reports/2026-12-09-engineering-maintenance.md#reliability-follow-up)

## Maintenance, architecture, and offline recognition assessment - December 9, 2026

This pass changes presentation, evaluation tooling, and documentation only. Detection, tracking,
lock-on, streaming, Factory-AIoT paths, MQTT configuration, firmware, and dependencies are unchanged.
No credential is stored in the repository.

### README architecture rendering

GitHub returned **Unable to render rich display** for the previous Mermaid block even though the same
block parsed locally. The block was replaced with `docs/architecture.svg`, a self-contained static
diagram with its own navy background so it stays legible in GitHub light and dark themes, plus
`docs/architecture.png` (2560x1600) as a fallback. The diagram separates ordinary webcam streaming,
offline computer vision research, and independent simulation, and shows the two separate Factory-AIoT
RTSP paths. Potential Mermaid causes were a GitHub renderer version that lags the local syntax and
label characters that a specific parser rejects; the exact incompatibility was not confirmed. The SVG
parses as XML, contains 80 text nodes, and the relative path `docs/architecture.svg` resolves from the
repository root. After synchronization, the authenticated GitHub README API rendered the image tag and
the contents API confirmed both assets on `main`; the report records the exact check.

### Offline recognition assessment

Evaluation used `training/recognition_report.py` with the shipped
`models/drone-yolo11n-finetuned-640.onnx`. It performs model-only inference (letterbox, plain NMS at
IoU 0.70) and a separate live-pipeline pass (box fusion, NMS, shipped gate). Matching is greedy at
IoU 0.50; an extra box overlapping an already matched truth at IoU >= 0.30 counts as a duplicate.
These are measured detections against annotations; the confidence column is the model's own score,
not a calibrated probability.

Positives: 1,553 held-out drone images after removing the 613 stems (28.3%) whose perceptual-hash
nearest neighbour was in train or validation.

| Confidence | Precision | Recall | F1 | Mean IoU | IoU >= 0.75 | Extra boxes | Duplicates/image | Images with duplicate |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.12 | 0.855 | 0.940 | 0.896 | 0.821 | 77.4% | 260 | 0.072 | 6.6% |
| 0.25 | 0.918 | 0.932 | 0.925 | 0.822 | 77.7% | 135 | 0.023 | 2.1% |
| 0.50 | 0.967 | 0.889 | 0.926 | 0.828 | 80.2% | 50 | 0.002 | 0.2% |

Negative controls: 2,216 leakage-free images (`runtime/clean-negatives`), made of 1,901 COCO val2017
images the shipped model never trained on and 315 confuser scenes/crops whose source image was unused
(airplane 86, bird 99, frisbee 36, kite 94). The 414 model-mined hard negatives are excluded because
they are selection-biased.

| Confidence | Model-only images fired | Model-only rate | Pipeline images fired | Pipeline rate |
| ---: | ---: | ---: | ---: | ---: |
| 0.12 | 135 / 2,216 | 6.09% | 135 / 2,216 | 6.09% |
| 0.25 | 84 / 2,216 | 3.79% | 84 / 2,216 | 3.79% |
| 0.50 | 48 / 2,216 | 2.17% | 48 / 2,216 | 2.17% |

At confidence 0.25, the clean COCO subset fired on 33 / 1,901 images (1.74%). The small confuser
subsets remain higher: airplane 20 / 86 (23.3%), bird 12 / 99 (12.1%), frisbee 5 / 36 (13.9%), kite
14 / 94 (14.9%). These rates reproduce the December 8 clean-control pass exactly, so the exported
model is stable across runs.

Representative failures, chosen as the clearest examples rather than as rates:

| Example | Observation |
| --- | --- |
| Clean COCO background, airplane on the ground | False positive at 0.914 |
| Airplane confuser crop | False positive at 0.919 |
| Bird confuser crop | False positive at 0.871 |
| Kite confuser (flag kite) | False positive at 0.706 |
| Frisbee scene with people | False positive at 0.730 |
| `test-000245.jpg` | Two ground-truth drones; three extra boxes on one drone |
| `test-000776.jpg` | Six ground-truth drones; one drone unmatched |
| `test-000845.jpg` | Matched drone at the 0.12 floor, below the 0.25 display tier |
| `test-000422.jpg` | Matched box at IoU 0.50, a loose localization at the match boundary |

A local montage was rendered at `runtime/recognition-failures.png` with
`runtime/recognition-failures-2026-12-09.json`. It is not committed because the positive and negative
controls come from third-party datasets. The aggregate metrics and filenames above are the
reproducible evidence. Licensing review for redistributing dataset imagery remains pending, and the
image-level leakage exclusion cannot remove same-flight clip correlation. Live recognition accuracy
was not measured and is not claimed to have improved.

### Live snapshot review (pipeline unchanged)

The 10:11-10:15 webcam session on December 9 saved 60 lock snapshots under `runtime/detections`.
Three were reviewed directly:

| Snapshot | Observed |
| --- | --- |
| `lock-20261209T031505-217.jpg` | 45% `LOCKED` on background equipment; 165x179 box touching the left frame edge; estimated range 1.9 m |
| `lock-20261209T031406-179.jpg` | 58% `LOCKED` on background equipment and a chair |
| `lock-20261209T031226-99.jpg` | One physical drone held up, but three simultaneous locks: the drone at 55%, its arm/propeller at 34%, and another person's hair and head at 34% |

These confirm the reported background, hair, duplicate-box, and low-confidence-lock failures in the
live pipeline. The snapshots show the displayed tracker state, but do not identify which transition
produced it. The snapshots contain people and are
retained locally only; they are not committed. No detection, tracking, or lock algorithm was changed
in this pass.

### Dashboard review

The local camera card now labels the publisher row **PUBLISHING** and states that Factory-AIoT player
status is an external service that is not inferred from the local camera. Local mode therefore reads
`LOCAL MODE`, while an actual live publisher reports `ONLINE` or its `publish_error`. Recognition
history keeps UTC timestamps, measured model confidence, and estimated range/bearing marked
unverified. Empty, stale, and offline states remain explicit. The simulated radar and replay retain
their **SIMULATION** badges and provenance captions.

Headless Chrome re-ran the seven-width, bench, radar, replay, standby, and startup checks after the
label change and reported no overflow, clipping, overlap, or console errors. The tracked captures were
regenerated:

- [Desktop dashboard](docs/screenshots/dashboard-desktop.png)
- [Mobile dashboard](docs/screenshots/dashboard-mobile.png)
- [Simulated radar](docs/screenshots/radar-simulated.png)
- [HUD render check](docs/screenshots/hud-render-check.png)

### Factory-AIoT connectivity review

The existing configuration matches the confirmed account details: RTSP host `iot-rtsp.kh-drdc.com`,
ordinary path `factory.io/Kaine/esp32_object_detechtion`, radar path
`factory.io/Kaine/skywatch_simulated_radar`, username default `Kaine`, MQTT broker
`iot-mqtt-broker.kh-drdc.com` over TLS on port 443. The RTSP password is read only from
`SKYWATCH_RTSP_PASSWORD`, popped from the environment before the encoder starts, and prompted with
`Read-Host -AsSecureString` when interactive and missing. No password, `.env`, or credential file is
tracked. Username and password are percent-encoded with `quote(..., safe='')`; a synthetic loopback
RTSP Basic `ANNOUNCE` round trip using a password containing `@ : / ? # % + &` and a space passed.

Today the workspace had no RTSP/MQTT password in the environment, no `.env`, no publisher, FFmpeg,
cloudflared, or tunnel process, and no listener on 18554 or 18555. The local dashboard therefore showed
`LOCAL MODE`. A Factory-AIoT widget showing **Camera is offline** cannot be attributed to
authentication or publishing from this state: no publish was attempted. The four failure classes are
distinct: local mode (no remote publish expected), authentication failure (`ANNOUNCE 401`),
publishing failure (`publish_error`, stalled encoder frame counter, queue drops), and playback failure
(widget or browser cannot decode an otherwise advancing publisher).

The previously reported webcam endurance failure after about 21 minutes 40 seconds matches the
December 8 run: publishing averaged 23.99 FPS until 15:40:55 ICT, 21 minutes 40 seconds after the
15:19:15 start, then averaged 6.74 FPS. Local capture stayed near 24 FPS, the dashboard still showed
`STREAM ONLINE`, and 8,637 frames were dropped in the queue feeding FFmpeg. No new 401 appeared in
that window. The queue drops establish backpressure at the encoder input. They do not identify
whether the encoder, tunnel, network, or ingest caused that backpressure. The upstream cause
and the December 8 401 root cause both remain unresolved.

### Regression and static checks

- `python -m unittest discover` passed all 36 tests.
- `python -m py_compile vision.py dashboard.py test_skywatch.py` passed.
- `node --check web/app.js` and `node --check web/radar.js` passed.
- Headless UI validation passed at 320, 430, 560, 900, 980, 981, and 1440 px.
- `git diff --check` passed.

## Factory-AIoT authentication recovery and live validation

On December 8, 2026, the operator confirmed signed-in playback of both the ordinary webcam and the independent simulated radar on the hosted Factory-AIoT dashboard. The operator also confirmed that the local GODEYE AI dashboard showed `STREAM ONLINE` at 1280×720 and approximately 24 FPS.

Earlier that day, both RTSP publishers logged `ANNOUNCE 401 Unauthorized` at 12:02:07 ICT (05:02:07 UTC) while local webcam capture continued. The subsequent successful authentication and hosted playback establish recovery. The exact cause of the earlier rejection and any account or server action that resolved it remain unconfirmed. A separate loopback check verified that the installed FFmpeg decoded URL-escaped credentials correctly for an RTSP Basic challenge using synthetic values.

### Recognition-disabled 30-minute publisher run

The existing authenticated session was sampled every five seconds from 15:19:15 to 15:49:15 ICT on December 8 (08:19:15–08:49:15 UTC). All 361 publisher telemetry reads and dashboard polls succeeded. The webcam stayed at 1280×720 with recognition disabled in every sample. Neither publisher logged a new 401. FPS is calculated from encoder frame-counter and telemetry timestamp deltas. CPU is mean and peak over five-second intervals in logical-core equivalents (1.0 is one fully utilized logical core). Memory is summed working set in MiB. Resource and restart measurements cover each publisher worker and its encoder, tunnel, and capture subprocesses where applicable. Counts are changes within the window.

| Metric | Ordinary webcam | Independent simulated radar |
| --- | ---: | ---: |
| Encoded frames advanced | 34,554 | 26,992 |
| Mean encoder FPS | 19.20 | 15.00 |
| Local webcam capture FPS, mean (min–max) | 24.00 (23.5–24.5) | — |
| Intervals with advancing frames | 336 / 360 | 360 / 360 |
| CPU, mean / peak logical cores | 0.552 / 1.337 | 0.077 / 0.212 |
| Working set, mean / peak MiB | 224.7 / 261.8 | 123.6 / 134.4 |
| Capture input drops | 0 | — |
| Drops in the queue feeding FFmpeg | 8,637 | 0 |
| FFmpeg-reported drops / duplicates | 0 / 0 | 0 / 0 |
| RTSP reconnects / observed process restarts | 0 / 0 | 0 / 0 |

The radar passed the publisher stability check. The webcam failed it. Webcam publishing averaged 23.99 FPS through 15:40:55 ICT, then 6.74 FPS for the remainder of the window. The encoder counter stayed unchanged in 24 sampled intervals, including runs of approximately 10 seconds. Local capture continued and the dashboard still reported `STREAM ONLINE`. The rising queue-drop count shows that the webcam publisher could not keep up with capture. The evidence does not locate the bottleneck in FFmpeg, the tunnel, or ingest. Correlate the degradation beginning around 08:41 UTC with encoder, Cloudflare, and RTSP ingest telemetry. The operator verified playback on both hosted widgets after authentication recovered. Continuous hosted browser decoding was outside the 30-minute measurement.

The pending UI/UX diff was reviewed. All 36 offline regression tests passed, and an isolated headless Chrome rerun passed at seven widths with replay, radar, bench, standby, and startup checks. JavaScript syntax checks and `git diff --check` passed. Local evidence is in `runtime/factory-authenticated-30min.jsonl` and `runtime/factory-authenticated-30min-summary.json`.

## Dashboard and HUD refinement after `2f07f84`

The dashboard now uses **RECOGNITION EVENTS** for records generated by the existing tracker confirmation event. Each row includes the event date and time in UTC, the model confidence at that instant, estimated range and bearing when available, and a link when a snapshot was saved. Standby and startup show compact status text until a camera frame is available. The HUD retains the GODEYE AI palette and uses a larger title, aligned stream and AI Vision values, and a compact header for narrow frames. HUD text is now rasterized through Pillow FreeType with locally installed system faces (Consolas for telemetry, Segoe UI bold for the wordmark) so glyphs match the dashboard's mono/sans split more closely than `FONT_HERSHEY_DUPLEX`; `cv2.putText` remains the fallback when Pillow or the fonts are unavailable. Detection, tracking, and streaming paths are unchanged.

Synthetic HUD state renders carry a visible **SIMULATION PREVIEW** watermark. The standby and startup fixtures use a plain grid backdrop without placeholder subject rectangles. The live camera region remains the primary element at every width, and the mobile dashboard keeps its single-column order.

The replay displays loading, buffering, or unavailable text as appropriate, with a delayed timeout message if the media file never becomes ready. The simulation badge sits below the native controls. The local replay endpoint supports single byte ranges for seeking and returns HTTP 404 when the recording is missing. The simulated radar uses brighter range rings, headings and sweep, with the controls below the plot, and a caption states that its sweep and markers are unlinked from live recognition.

### `vision.json` observability

The earlier 30-minute run saw four isolated `idle` samples while the capture counter continued. The telemetry writer uses a temporary file and `os.replace`. The old reader mapped every read or parse error to `idle`, so the recorded samples do not identify the underlying error. A short Windows sharing or file-availability error is consistent with the symptom. The new reader retries missing-file and permission errors twice at 10 ms intervals and retains the last valid report through a transient failure. After five seconds it marks an active cached report `stale` and retains its history. Report reads and event deduplication are serialized across dashboard pollers.

The automated regression injects a missing file, permission errors and malformed JSON. It verifies retries, cached history, stale and stopped transitions, and deduplication across repeated polls. The original Windows failure mode remains unconfirmed. The 30-minute live-camera run below predates this refinement.

### Updated captures

Each checked-in capture is marked **SIMULATION PREVIEW**. The dashboard captures use an isolated loopback fixture with synthetic camera frames and event history. The HUD composite uses the production renderer on three synthetic frames, covering standby, startup, and active with both green `LOCKED` and amber `VERIFYING` borders, and each frame carries a baked-in **SIMULATION PREVIEW** watermark. [Desktop dashboard](docs/screenshots/dashboard-desktop.png) · [Mobile dashboard](docs/screenshots/dashboard-mobile.png) · [Simulated radar](docs/screenshots/radar-simulated.png) · [HUD render check](docs/screenshots/hud-render-check.png)

### Regression results

- `python -m unittest discover` passed all 36 tests, including telemetry fault injection and HTTP replay range assertions.
- `python -B test_annotated_rtsp.py runtime/coffee.png` decoded all 60 annotated frames on the local RTSP receiver and reported zero detections on the coffee fixture.
- Headless Chrome passed at 320, 430, 560, 900, 980, 981, and 1440 px. Checks covered overflow, header clipping and overlap, replay loading, playback, seeking, buffering recovery, missing media, and separation of the native controls from the simulation badge. Standby and startup each showed a single line of preview status. The radar animated, held its sweep when paused, and redrew on a range change while paused. The browser reported zero JavaScript exceptions or console errors.
- Python compilation, JavaScript syntax checks, and `git diff --check` passed. Verification used offline fixtures and loopback services. The physical webcam and remote Factory-AIoT feeds were outside this verification run.

## Final interface and system validation — December 8, 2026

This pass validates the rebranded build without changing any detection, tracking, fusion, ROI,
confidence, stream, firmware, or credential setting. It adds a held-out leakage audit, a corrected
offline accuracy pass, a 30-minute recognition-disabled stability run, and a repeatable headless
interface/radar check. The detector and exported model are unchanged.

### Held-out split leakage audit

The 2,166 held-out positives come from a random image-level split, so adjacent frames from the same
flight can land in both training and test. `runtime/leakage-audit.py` hashed every split image
(MD5 plus a 64-bit 9×8 difference hash) and found the nearest train/val neighbour for each test
image.

| Nearest-neighbour dHash distance | Test images | Share of 2,166 |
| ---: | ---: | ---: |
| Exact MD5 | 0 | 0.0% |
| ≤ 0 | 62 | 2.9% |
| ≤ 2 | 183 | 8.4% |
| ≤ 4 | 351 | 16.2% |
| **≤ 6 (primary exclusion)** | **613** | **28.3%** |
| ≤ 8 | 924 | 42.7% |
| ≤ 10 | 1,305 | 60.2% |
| ≤ 12 | 1,610 | 74.3% |
| ≤ 16 | 2,079 | 96.0% |

No test file was byte-identical to a train/val file, but 62 shared a distance-0 dHash and the median
distance was 9 (p25 6, p75 13). At the primary threshold, 564 matches were in `train` and 49 in
`val`; 1,553 test images remained. This is frame-level overlap, not filename overlap. Because the
source clips are not recorded, near-duplicate exclusion cannot remove all same-flight correlation;
the ≤ 16 row shows how saturated the source is with similar frames.

### Corrected leak-free offline accuracy

`training/recognition_report.py` re-ran the shipped 640 ONNX with the same letterbox, plain NMS
(IoU 0.70), match IoU 0.50, duplicate IoU 0.30, and thresholds as the December 7 pass, excluding the
613 stems whose dHash distance was ≤ 6 from train/val. The duplicate counter was also corrected:
only an extra box overlapping an already matched truth counts as a duplicate, so this fix lowers the
reported duplicate count without changing precision, recall, or false negatives.

| Confidence | Precision | Recall | F1 | Mean IoU | IoU ≥ 0.75 | Duplicates/image | Images with duplicate |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.10 | 0.831 | 0.945 | 0.884 | 0.820 | 77.2% | 0.090 | 8.1% |
| 0.25 | 0.918 | 0.932 | 0.925 | 0.822 | 77.7% | 0.023 | 2.1% |
| 0.50 | 0.967 | 0.889 | 0.926 | 0.828 | 80.2% | 0.002 | 0.2% |

Compared with the December 7 contaminated pass, leakage inflated F1 by about 0.5 points at 0.25
(0.930 → 0.925) and 0.4 points at 0.50 (0.930 → 0.926); precision changed by ≤ 0.005 and recall by
≤ 0.007. The previous duplicate rates were also overstated by the old counting rule. The model is
therefore stable, but the earlier 2,166-image figures were slightly optimistic and are superseded
for headline claims.

### Leakage-free negative controls

The shipped model was trained on `training/data_curated`, which includes 3,600 empty-label negatives
sampled from COCO val2017 and diagnostic room captures. Evaluating on those same images measures
retention, not generalization. `runtime/build-clean-negatives.py` kept only the 1,901 COCO val2017
images that the model never trained on (the other 3,099 of 5,000 were used as training negatives)
and 315 confuser scenes/crops whose source COCO image was unused (airplane 86, bird 99, frisbee 36,
kite 94; 522 confuser files were skipped because their source was used). The 414 saved hard
negatives are model-mined false positives and are reported separately.

Model-only (plain NMS), percentage of images with at least one box:

| Confidence | All clean (2,216) | COCO (1,901) | Airplane (86) | Bird (99) | Frisbee (36) | Kite (94) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.10 | 6.7% | 3.5% | 27.9% | 17.2% | 19.4% | 37.2% |
| 0.25 | 3.8% | 1.7% | 23.3% | 12.1% | 13.9% | 14.9% |
| 0.50 | 2.2% | 1.0% | 17.4% | 7.1% | 2.8% | 7.5% |

Live pipeline (fusion + NMS + shipped gate): 6.1% of all clean controls at 0.12, 3.8% at 0.25, and
2.2% at 0.50; the 0.12 COCO rate was 3.1%, airplane 25.6%, bird 17.2%, frisbee 16.7%, kite 33.0%.

Hard negatives, 414 images (selection-biased, not a random control): 37.0% at 0.10, 26.3% at 0.25,
13.8% at 0.50, and 35.0% through the pipeline at 0.12. These must not be pooled with the clean
controls.

The clean COCO rate (1.7% at 0.25) is the best generalization estimate. The 86–99-image confuser
subsets remain high and are small, so their per-class percentages have wide uncertainty. Airplanes,
kites, and small thrown objects are still the main false-box sources; 100% accuracy is not claimed.

### 30-minute recognition-disabled stability run

Command: `start.ps1 -Mode Local -NoRecognize -RunSeconds 1800` with
`runtime/final-monitor.py --seconds 1830`. The launcher ran 1,810.44 s wall-clock (the extra time is
monitor shutdown), sampling every 5 s (362 samples); the dashboard was ready at 10.0 s.
`recognition_enabled` stayed `false`, `camera_id` `CAM-01`, resolution `1280x720` throughout.

| Metric | Result |
| --- | --- |
| Mean / minimum FPS | 23.947 / 22.68 |
| Maximum FPS / 5th percentile | 24.5 / 23.5 |
| Samples below 23.5 FPS | 5 of 362 |
| Capture FPS (counter delta) | 23.994 |
| Mean / p95 / max CPU | 0.217 / 0.344 / 0.434 cores (0.68% of 32 logical) |
| Mean / peak RSS | 297.2 / 307.7 MB |
| Steady RSS drift (30 s → end) | 284.9 → 299.7 MB (+14.8 MB) |
| Dropped input frames | +2 (one at ~1,380 s, one at ~1,445 s) |
| Retries / RTSP reconnects / encoder queue drops | 0 / 0 / 0 |
| Dashboard failures | 1 at elapsed 0 s (pre-bind `URLError`); 0 in 359 samples from 15 s onward |
| Dashboard latency mean / p95 / max | 26.6 / 31.0 / 2,080.6 ms (max is startup only) |
| Uptime decreases / capture counter resets | 0 / 0 |
| Process restarts | 0 |

The dashboard reported `idle` on four isolated samples (475, 630, 730, 845 s) and on the initial
pre-ready sample. The next sample returned `local recognition` with a continuous capture counter.
The reader handled any read or parse failure as `idle`, so these samples cannot establish the exact
failure at the telemetry file. Shutdown released port 8765 and
left no launcher, recognition, or monitor process. The zero-byte `runtime/launcher.lock` and
`runtime/webcam.lock` files are persistent sentinels rather than held locks; both byte locks were
re-acquired and released after shutdown, and a following launch started normally.

This run measures the recognition-disabled webcam/HUD path. It does not measure detection accuracy
or the enabled inference loop.

### Interface, HUD, and simulated radar

`runtime/ui-check.mjs` drove headless Chrome at 1440, 980, 900, and 430 px against a live
recognition-disabled dashboard:

- No horizontal overflow and no clipped header/camera fields at any width; the brand and status
  strip did not overlap.
- The status strip read `CAM-01`, `ONLINE`, `24.x FPS`, `1280x720`, `LOCAL MODE`, and `STANDBY`
  (recognition disabled). The palette tokens matched the shipped CSS.
- The local preview was visible, complete, and 1280×720 at every width.
- Two `SIMULATION` badges were present. The replay badge read
  `DRONE #01 | LOCKED | SIMULATION` in green (`rgb(34,197,94)`), and the strip `SIMULATION` badge was
  amber (`rgb(245,158,11)`), so the illustrative lock is explicitly separated from live recognition.
- The dashboard radar produced three distinct frames (16,331 lit pixels); the standalone
  `/radar` page showed `SIMULATED RADAR` / `SIMULATION`, animated, held still when paused, and
  redrew on a range change without overflow.
- The web type scale stayed consistent at every width: the title was Inter 700 at 36 px (25.6 px at
  the narrow breakpoint), the subtitle and telemetry used the monospaced stack at 11.84 / 13.44 /
  9.92 px, and no field was clipped.
- The bench view showed MQTT/ESP32 `OFFLINE`, relay `—`, and disabled relay buttons in Local mode.
- No console errors or `Runtime.exceptionThrown` events were captured.

`runtime/hud-render-check.py` rendered the production `vision.annotate` at 1280×720 in three frames
covering four HUD states: `STANDBY`, `STARTING`, and `ACTIVE` with simultaneous `LOCKED` and
`VERIFYING` boxes. `FONT_HERSHEY_DUPLEX` is unchanged; the sampled label borders were green
`(34,197,94)` for `LOCKED` and amber `(245,158,11)` for `VERIFYING`. The frames are synthetic, not
camera captures, and are saved under `runtime/hud-render/` for visual inspection.

### Regression and static checks

- `.\.venv\Scripts\python.exe -m unittest test_skywatch -v`: **35/35 passed** in 2.765 s.
- `node --check web\app.js`, `web\radar.js`, and `runtime\ui-check.mjs`: passed.
- `python -m py_compile` on the runtime, dashboard, vision, launcher, and report modules: passed.
- PowerShell may print a cosmetic `NativeCommandError` wrapper around unittest's stderr output;
  the process exit code was 0.

### Unverified and limits

- Factory-AIoT signed-in playback was not exercised: no `SKYWATCH_RTSP_PASSWORD`,
  `SKYWATCH_MQTT_PASSWORD`, or `.env` is present. Local and composed-stream behavior only.
- No physical drone was flown in this pass. Live `LOCKED`/`VERIFYING` behavior on a real target,
  face/hair false positives, multi-box merging, and count accuracy remain dependent on the camera
  scene and were not re-measured here.
- The 30-minute run used `-NoRecognize`; recognition-enabled 30-minute stability is still unmeasured.
- Screenshots require human visual review; the automated pass checks geometry, labels, colors, and
  animation, not aesthetic quality. Fresh captures are in `runtime/ui-check/`.
- The leakage exclusion is image-level and cannot fully remove same-flight clip correlation.
- Hard negatives are selection-biased and are not a generalization estimate.
- 100% accuracy is not achievable with this model and is not claimed.

### Reproduction artifacts

This pass used local validation scripts under the Git-ignored `runtime/` folder:
`leakage-audit.py`, `build-clean-negatives.py`, `analyze-stability.py`, `final-monitor.py`,
`ui-check.mjs`, and `hud-render-check.py`. Evidence is retained under `runtime/leakage/`,
`runtime/clean-negatives/`, `runtime/final-30min-summary.json`,
`runtime/final-30min-analysis.json`, `runtime/ui-check/`, `runtime/hud-render/`, and
`training/runs/recognition-report-640-clean.json` plus `training/runs/hard-negatives-640.json`.

## Offline recognition accuracy and interface regression — December 7, 2026

> **Accuracy note:** the negative controls in this section were later found to include images the
> shipped model trained on. Use the December 8 leakage-audited pass above for headline accuracy and
> false-positive claims. The detection, tracking, and interface results remain valid.

This round rebranded the presentation layer to GODEYE AI and measured the existing detector
offline. No detection, tracking, fusion, ROI, or publishing algorithm was changed, and the model
was not retrained.

### Method

- **Detector.** `models/drone-yolo11n-finetuned-640.onnx`, evaluated on the 2,166-image held-out
  drone test split of `training/data_curated_full` with 2,256 ground-truth boxes. Ultralytics
  previously scored the same split at P 0.949 / R 0.921 / mAP50 0.948 / mAP50-95 0.663.
- **Model-only pass.** `training/recognition_report.py` reuses the live letterbox preprocessing and
  ONNX inference, then applies plain NMS at IoU 0.70. This isolates the exported model and excludes
  the live `fuse_boxes` merge and ROI crops.
- **Matching.** A prediction matches an unmatched ground-truth box at IoU 0.50, greedily by
  confidence. A further unmatched prediction above IoU 0.30 of a matched truth counts as a
  duplicate. These per-box figures use IoU-0.50 greedy matching and are not directly interchangeable
  with the Ultralytics mAP protocol; the small difference from the published P 0.949 / R 0.921 is
  expected.
- **Negative controls (superseded).** 6,251 non-drone images with no labels: 837 confusion-class
  images (airplane 217, bird 265, frisbee 143, kite 212), 5,000 COCO 2017 val images, and 414 saved
  hard negatives from earlier room/diagnostic captures. Some COCO images and confuser crops were
  also used as training negatives, and the hard negatives were model-mined, so these rows measure
  retention and selection bias rather than fresh generalization. The December 8 pass below reports
  leakage-free controls instead.
- **Live-pipeline pass.** The same negatives also ran through `DroneDetector.detect` (box fusion,
  static/motion gates, shipped 0.12 default) to show the cost of the live heuristics separately.

### Drone test split (model-only, plain NMS)

| Confidence | Precision | Recall | F1 | Mean IoU | IoU ≥ 0.75 | Duplicates/image | Images with duplicate |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.10 | 0.834 | 0.947 | 0.887 | 0.816 | 76.3% | 0.120 | 10.3% |
| 0.25 | 0.923 | 0.937 | 0.930 | 0.818 | 76.7% | 0.046 | 4.2% |
| 0.50 | 0.967 | 0.895 | 0.930 | 0.823 | 79.0% | 0.018 | 1.8% |

At 0.25, 2,114 truths were matched, 176 false positives remained, and 142 truths were missed across
2,290 predictions.

### Non-drone controls

Model-only (plain NMS), percentage of images with at least one box:

| Confidence | All 6,251 | Airplane (217) | Bird (265) | Frisbee (143) | Kite (212) | COCO val (5,000) | Hard negatives (414) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0.10 | 7.8% | 27.7% | 17.7% | 11.2% | 30.7% | 2.9% | 37.0% |
| 0.25 | 4.9% | 21.7% | 10.2% | 4.9% | 17.0% | 1.5% | 26.3% |
| 0.50 | 2.5% | 15.7% | 4.9% | 1.4% | 8.5% | 0.7% | 13.8% |

Through the live pipeline at the shipped gate, 445 of 6,251 (7.1%) fired at 0.12; the 0.25 and 0.50
rows matched the model-only rates. Airplanes, kites, and the saved room negatives remain the main
sources of false boxes, so a clean result is not established and 100% accuracy is not achievable
with this build.

### Interface regression

All 35 Python regressions passed in 2.98 s after the visual changes. A headless Chrome pass at
1440/980/900/430 px found no horizontal overflow and no clipped header fields; the status strip
showed CAM-01, the vision state, uptime, and UTC at every width, and the labeled simulation badge
was present on the replay. A 20-second bounded local run opened the Integrated Webcam at 1280×720,
reported `camera_id CAM-01` and `resolution 1280x720` at 24.0 FPS, and exited cleanly. Live
Factory-AIoT publishing, signed-in playback, and physical-drone tracking were not exercised in this
round; the camera was pointed at a room scene with no drone.

## Strict drone-only retrain — December 5, 2026

The live model previously boxed faces, hair, and ordinary room objects because it had only ever
seen drone images plus empty room frames. This round teaches it what a drone is **not**.

- **Data.** The 21,660 labeled drone images already on disk (`test.tar`, 22,464 boxes) were re-split
  80/10/10 into **17,328 train / 2,166 val / 2,166 held-out test** with hard links. `build_dataset.py`
  added **3,000 COCO 2017 val photos** as empty-label negatives in train and **600** in val. COCO is
  Flickr-sourced worldwide imagery of people, faces, heads, animals, streets, rooms, and objects. The
  `runtime/diag*` room captures were available as additional hard negatives.
- **Training.** 30 epochs at 640 from `training/runs/drone-finetune-hardneg2/weights/best.pt`,
  `lr0 0.005`, batch 24, RTX 4080 Laptop. Validation curve (2,766 images, drones + negatives) ended at
  **precision 0.949, recall 0.926, mAP50 0.953, mAP50-95 0.679**; epoch 30 was the best epoch.
- **Held-out test (2,166 clean drone images, never trained on).** 640 export: **P 0.949 / R 0.921 /
  mAP50 0.948 / mAP50-95 0.663**. 480 export: **P 0.958 / R 0.905 / mAP50 0.940 / mAP50-95 0.654**.
- **False positives on 1,500 COCO non-drone images** (`training/false_positive_check.py`, the same
  images used as training negatives, so this measures retention rather than fresh generalization):

| Export | Images with any box ≥ 0.15 | Images with a box ≥ 0.50 | Boxes per image |
| --- | ---: | ---: | ---: |
| previous 480 | 58.87% | 27.00% | 0.706 |
| previous 640 | 64.73% | 28.87% | 0.833 |
| **new 480** | **3.07%** | **0.93%** | **0.035** |
| **new 640** | **2.00%** | **0.47%** | **0.023** |

That is a **97% reduction** in high-confidence false fires (27.0% → 0.93% at 480, 28.9% → 0.47% at
640). The remaining low-confidence boxes sit under the live `SKYWATCH_STATIC_CONFIDENCE` gate of 0.60
unless they also persist motion, so they should not lock a target.

- **Previous checkpoint, same held-out images:** 480 P 0.930 / R 0.888 / mAP50 0.931 / mAP50-95
  0.611; 640 P 0.931 / R 0.864 / mAP50 0.918 / mAP50-95 0.602. The retrain therefore improved drone
  recall as well as suppressing non-drones.
- **Published.** `models/drone-yolo11n-finetuned-480.onnx`
  (`2EF3A56F0AB4F285…`) and `-640.onnx` (`6BFB018C391A619F…`), the metrics JSON, and the curated
  dataset (split into 24 × 100 MB parts with `manifest.json` and `SHA256SUMS.txt`) are attached to
  the GitHub release `drone-detector-v1`.

## Tracker false-lock hardening — December 4, 2026

- Review of the December 3 diagnostics (`runtime/diag/events.jsonl`) found the tracker locking onto background instead of following one target. The 169-second capture recorded 1,398 model-detection samples, 54 track starts (46 already locked), and 2,289 candidate boxes. Locked start boxes were as small as **6×6**, and consecutive locked starts jumped as far as **714 px** across the frame. The smallest detector output was 27×31, so the collapse and the jumps were produced by tracking state, not by the detector.
- The tracker now clamps a locked box to 30–300% of its confirmed size with a 12 px absolute floor, re-acquires only within 3.0 box lengths of the prediction, and requires motion-only candidates to hold for three consecutive moving ticks before a track starts. These guards prevent the observed size collapse and cross-frame jumps.
- Three new regressions cover the collapse floor, rejection of a far high-confidence re-acquire, and the extra motion confirmation; all **19 tests pass** in 2.309 seconds.
- A bounded 30-second live run then exposed a remaining defect: optical flow refreshes tracking every frame, so a locked box that no longer sees a real detection never reached the 30-second limit. The first post-fix run produced one false lock that stayed visible for the whole sample, though its box no longer collapsed below the new floor.
- The tracker now also expires a lock after `SKYWATCH_LOCK_FLOW_MAX_AGE` (default 2.5 seconds) without a new model or motion detection. A fourth regression covers this; all **20 tests pass** in 2.303 seconds.
- A second bounded live run (30 seconds, recognition only, no publishing, archived to `runtime/diag-run1`) recorded 3 short locks lasting 3.7, 6.3, and 8.1 seconds, with all three ending before the run stopped. The final drone state was `visible: false`, the smallest candidate box was 57 px, no box collapsed to a degenerate size, and there were zero retries. The webcam averaged 23.5 FPS with 11.0 ms inference. The motion fallback and weak detector still produced brief false locks on the room scene, so false positives are reduced and bounded but not eliminated. No Factory-AIoT publishing or playback was part of these runs.
- Those short locks were motion-only. The tracker now labels a motion-only track `MOTION` and does not set the `LOCKED` targeting state until a model detection matches it; model detections also win association ties and start-candidate selection. Two regressions cover the non-locking motion track and its upgrade to a model-confirmed lock. All **22 tests pass** in 2.187 seconds.
- A third bounded live run (30 seconds, recognition only) recorded 6 motion tracks and 0 locked starts. Its final state was `visible: true`, `source: motion`, `locked: false`, so the HUD no longer claims a drone target from room motion. The largest motion box was 648×406 px and lasted 8.7 seconds; motion boxes are still reported, but only as `MOTION` until YOLO confirms them.

## Offline passive detection check

The current one-class ONNX detector was run directly on seven saved images resized to 1280×720 using the checked-out default confidence floor of 0.15. This check used the detector alone. Existing tracking state and live publishers were outside the test.

| Saved image | Detector output | Review |
| --- | --- | --- |
| `fpv-public-quadrocopter.jpg` | One box at 63.2%, `(123, 0, 172, 103)` | Positive fixture produced an edge-clipped box. The earlier annotated replay also shows the box missing the visible airframe. Full-airframe coverage was not verified for this run. |
| `fpv-public-race-drones.jpg` | One box at 15.6% | One candidate on a multi-drone fixture. Individual drone coverage was not scored. |
| `composite-220-center.jpg` | No boxes | The pasted object is visually ambiguous. Excluded from positive-case scoring. |
| `coffee.png` | No boxes | Negative control passed. |
| `live-drone-detection-best.jpg` | One box at 19.6% | The box again falls on hair in the saved preview. |
| `live-drone-detection.jpg` | Three boxes at 17.2–38.2% | The prior ceiling alert was a false positive. These are new outputs on the saved, annotated image. |
| `live-drone-detection-verified.jpg` | One box at 62.1% | The image does not visibly confirm a drone at the reported location. |

These examples show misses in box coverage and false alarms on ordinary scenes. They are too few and too heterogeneous for an accuracy estimate. All 16 regressions passed. The webcam and independent radar were still publishing. Webcam recognition remained disabled and no runtime code or configuration changed.

### Prerecorded motion check

The only video found under `runtime/` and `web/` was the 9.9-second Ingenuity replay. The current detector produced at least one candidate on all 22 sampled frames. A box near `(244, 419)` recurred while the aircraft changed position. The replay contact sheet shows the aircraft elsewhere at takeoff and above the frame during part of the flight, so the candidate count does not establish aircraft detection or following. The clip is useful for reviewing persistent background false alarms. It does not substitute for a labeled FPV webcam clip. All 16 regressions passed again. Both live feeds stayed active, with webcam recognition disabled.

## Recognition-disabled webcam throughput investigation — December 3, 2026

- In the earlier 601-second run, capture kept pace while the single-frame encoder handoff discarded 2,728 pending frames. The writer calls FFmpeg's stdin synchronously. When FFmpeg or its output path stops draining fast enough, this queue drops superseded frames before FFmpeg can count them. The earlier FFmpeg drop counter of zero is consistent with that failure mode. The handoff counter identifies where the loss occurred. The cause of the intermittent stall remains unconfirmed.
- With the existing streams running, three local tests fed a translated 720p preview fixture at 24 FPS for 480 frames each. Raw input to null output, production libx264 to null output, and production libx264 to a loopback RTSP receiver all accepted and processed every frame with zero queue drops. Stdin write p95 was **0.65 ms**, **1.20 ms**, and **1.58 ms**, respectively. These controlled tests establish local capacity for the fixture. The hosted Cloudflare and RTSP path and earlier live scene conditions were outside the local comparisons.
- A new **91.03-second** recognition-disabled live sample encoded **24.10 webcam FPS** and **14.90 radar FPS**, measured from frame-counter deltas. It added zero skipped inputs, queue drops, and reconnects on either feed. Webcam capture-to-completed-stdin-write latency was **2.83 ms median and 5.13 ms p95** over the latest 900 successful writes. The webcam FFmpeg encoder averaged **0.627 logical cores** and used **57.19 MiB** working set at the end. Its tunnel averaged **0.012 cores** and used **33.71 MiB**. The earlier slowdown did not recur in this sample.
- All 16 regressions passed in 2.217 seconds. No stream was interrupted and no code or configuration change was made. A post-fix ten-minute test was therefore not run. Dashboard 13 was open in Chrome, but a foreground terminal obscured the webcam tile during observations. Hosted webcam playback remains unverified.

## Live restart validation checkpoint — December 3, 2026

- All 16 tests passed in 2.204 seconds, including manual relay feedback and MQTT reconnect over loopback.
- After approval, a console Ctrl+C stopped the live launcher. Its tracked descendants all exited, including the DirectShow capture process, both FFmpeg encoders, and both cloudflared tunnels. The launcher and webcam locks could both be reacquired. The subsequent DirectShow test also confirmed that the physical device could be reopened.
- Direct-device fault injection used the production 1280×720 DirectShow capture and snapshot code with an empty detector and isolated output files. Making `state.json` a directory caused one snapshot warning. The run continued to the last reported sample at 149 frames and 23.68 FPS, with zero skipped input frames and zero retries. It exited with code 0 and removed its preview.
- The live launcher restarted on port 8765 with recognition disabled. Fresh telemetry confirmed both camera and independent radar publishing on the existing paths. On Factory-AIoT dashboard 13, the radar widget showed **Live** and an advancing sweep. The hosted webcam card was obscured by a foreground terminal during browser observations, and Windows Computer Use could not activate Chrome. Hosted webcam playback remains unverified. The local dashboard displayed a moving webcam preview with the `LIVE VIDEO FEED` HUD.
- The recognition-disabled publisher run lasted **601.12 seconds**. Both feeds reported fresh publishing state in **293 of 294 samples**. One sample failed the combined freshness and publishing check. Neither encoder nor tunnel PID changed, and neither publisher recorded a reconnect. The webcam averaged **23.97 application FPS** and **22.61 reported encoder FPS** (range 19.89–23.91). Encoder frame-count throughput across the full window was **19.45 FPS** (11,693 frames). Of 14,430 captured frames, one was skipped at the capture handoff and **2,728 were dropped by the encoder input queue**. FFmpeg reported zero internal drops or duplicates. This run did not sustain 24 FPS through encoding. The radar averaged **14.94 reported encoder FPS**, encoded 9,021 frames, and added zero queue drops, FFmpeg drops, or duplicates.
- The sampled launcher process tree averaged **0.85 logical CPU cores**, or about **2.65%** of the 32-logical-CPU host, with an interval peak of **1.81 cores**. Summed working set averaged **421.88 MiB** (range 411.79–438.02 MiB). The metrics are in `runtime/stability-no-recognition.json`. The first monitoring attempt stopped because of a sampler error. The reported window is the completed rerun. The two publishers were left running.

## Follow-up fault injection and live publisher sample — December 3, 2026

- **Snapshot failure with physical webcam input.** The active publisher held the webcam lock. A separate process ran the patched recognition loop with fresh 1280×720 JPEGs from the active Integrated Webcam preview, an empty detector, and isolated output files. A directory at the diagnostic `state.json` path forced a real filesystem write failure after the first diagnostic JPEG. Both four-second runs logged the snapshot warning, continued writing output previews (27 and 28), and exited with code 0 and zero capture retries. Both removed their output preview at shutdown. This verifies fault handling and stop/restart in the isolated loop. Direct DirectShow capture and the full Windows launcher lifecycle were outside this test.
- **30.81-second sample of the running publishers.** Webcam telemetry ended at 23.88 FPS with 730 new input frames. The camera encoder reported 23.88–23.89 FPS and the independent radar encoder reported 14.96–14.97 FPS. Both encoder PIDs stayed the same. Capture skips, queue drops, encoder drops and duplicates, and reconnect counters all had zero increments during the sample. The sampled Python services, FFmpeg processes and tunnels had a summed working set of 466.6–473.0 MiB and averaged 1.43 logical CPU cores, about 4.5% of the machine's 32 logical CPUs. This was a short sample with recognition enabled.
- **Crash investigation.** The running radar log contains four broken-pipe messages followed by a new first-published-frame message. Its telemetry showed one prior reconnect and active publishing. The workshop log contains two broken-pipe and two origin-connection messages. The Windows Application log query for event IDs 1000, 1001, and 1002 over three days returned 3,788 entries, with zero mentioning Python, FFmpeg, or cloudflared. The evidence shows a recovered transport failure. The reported application crash remains unexplained.
- **Regressions and open live checks.** All 16 Python tests passed again. The active publisher still had recognition enabled, and the validation process had neither Factory-AIoT password. The active camera and radar were left running. Factory-AIoT browser playback with recognition disabled, full live launcher shutdown/restart, and direct-device fault injection remain unverified. This follow-up changed only this validation record.

## Evidence review and stability follow-up — December 3, 2026

- Review of the saved images supersedes the live detection claims below. `live-drone-detection-best.jpg` labels the edge of a person's hair **DRONE 70%**. `live-drone-detection.jpg` labels a patch of ceiling **DRONE 39%**. `live-drone-detection-verified.jpg` has no visible box and does not visually substantiate the replayed detector score. The saved image hashes still match the recorded values. None of these frames verifies a physical drone detection.
- `drone-pipeline-preview.jpg` shows a real quadcopter in a controlled image, but the **DRONE 54%** overlay sits at the top of the frame and leaves the visible body and arms outside the box. The earlier moving-fixture run exercised the video and annotation path. Its label counts and box displacement do not establish localization accuracy. Physical detection accuracy remains unverified.
- A live telemetry spot check showed 24.0 application FPS, 23.85 camera encoder FPS, and 14.95 radar encoder FPS. At 1,052 seconds, the camera reported 115 skipped input frames, 41 encoder queue drops, 32.64 ms for the sampled inference, and zero camera retries and RTSP reconnects. The two encoder processes and two tunnels used roughly 161 MiB of summed working set in a separate spot check. These are local samples. Factory-AIoT playback and long-run resource trends were not measured in this review.
- Historical workshop logs recorded encoder broken pipes and Cloudflare origin failures. The current logs also recorded a radar broken pipe. The launcher treats an exited child as fatal to the session. A three-day Windows Application log query returned no matching Python, FFmpeg, or cloudflared fault or hang records, so the cause of any reported application exit remains open. A separate code review found that optional diagnostic-file failures could interrupt webcam capture. The runtime now logs the failure and continues video with diagnostic snapshots disabled for that capture session.

- All 16 Python regressions passed, including loopback MQTT reconnect and manual relay feedback. Dependency and dashboard JavaScript checks passed. The local RTSP receiver decoded 60 HUD-annotated frames from the coffee negative control with zero detections. The running webcam session was left in place, so the diagnostics fix has not been exercised on the live webcam.

## Historical live detection claims — December 2, 2026

**Superseded by the December 3 image review above.**

- At 16:09:33 +07:00 a physical FPV drone was placed in front of the running Integrated Webcam. Live telemetry changed from `drone.visible: false` to `true` and reported `detections: ["DRONE"]`. The first confirmed capture was at `(608, 469, 40, 35)` with confidence `0.4013` and `tracking: true`; re-running the detector on the saved preview returned **DRONE 38%**.
- A 60-second capture sampled 22 visible telemetry updates with mean confidence `0.4645` and a peak of `0.7002`. A second aligned capture re-ran the detector directly on `runtime/preview.jpg` and saved **DRONE 62.7%** at `(831, 330, 49, 38)` in `runtime/live-drone-detection-verified.jpg` at 16:12:12 +07:00.
- The running publisher stayed at 24.0 FPS with 13.47–17.91 ms inference, zero dropped input frames, and encoder FPS of 23.53–23.55. The existing RTSP reconnect count remained 2. Evidence files are `runtime/live-drone-detection.jpg` (SHA-256 `BE6726DB1416800A091B5B0B09F9408092199780B77D9BF55C23AA856EB961D2`), `runtime/live-drone-detection-best.jpg` (`6677B5F12F0DA6E917E0AC76621157CB92A8D9B7D07C9B39D40B655A1B8AE517`), and `runtime/live-drone-detection-verified.jpg` (`1B2D0896E48CCF3AEA8248711F4CA7DF6F175A05991B2525B7BA6C9DB58F8FAD`), with matching JSON records.
- CLIP crop checks on the live detections were mixed: `verified-tight` ranked other object or scene at 73.9%, while `verified-context` ranked other object or scene at 60.2%. CLIP also rejected a known FPV fixture tight crop, so it was not used to accept or reject the live box. The live detection is based on YOLO telemetry plus the saved annotated previews.

## Live drone-only recognition — December 2, 2026

- The live camera path now uses the one-class `yolo11n-drone-480.onnx` model at a 0.35 confidence threshold and draws only green **DRONE** boxes. The model SHA-256 is `18ED145BBD5CA83163ECF9E6513C8B6F36715749A13C377220FDC14117EE5F02`.
- On a 1280×720 FPV quadcopter fixture the model returned **DRONE 63%** at `(164, 3, 108, 72)`. The Ingenuity frame returned **DRONE 50%**. The racing-drone lineup, coffee image, and ordinary-object preview returned no detections. A repeated-image benchmark measured 39.65 ms median, 43.64 ms p95, and 26.1 inference FPS at 480 pixels.
- The production recognition loop was exercised without the physical webcam by feeding 120 controlled 1280×720 frames through `recognize.run`. It annotated **DRONE** on 119 frames at **24.0 FPS**, followed a moving drone box by **233 pixels**, and recorded 20.17 ms inference, 40 preview JPEG updates, and `detections: ["DRONE"]` in telemetry. A separate empty-scene run cleared the box **0.813 seconds** after the drone scene ended and left `drone.visible: false`.
- The detector returned one drone on all 30 benchmark frames. On the active live camera preview, the new model returned zero detections across 20 samples while the old NanoDet build reported a chair. No physical drone was present in the current camera view. OpenCV decoding is covered for both standard YOLO tensors and YOLO26 end-to-end output. Eight Python regressions passed, including tracker hold, optical-flow following, 0.8-second expiry, and off-screen rejection. The loopback annotated-RTSP test decoded 60 frames and reported `DRONE`. Python compilation and the JavaScript syntax check passed.
- `setup.ps1` now downloads and hash-checks the drone model, and `start.ps1` enables drone recognition by default. `-NoRecognize` restores the HUD-only path. The existing live and radar publishers remained active at 24.0 FPS and their configured Factory-AIoT paths; the local dashboard served the updated **AI VISION** label and radar page.
- A physical FPV drone was later detected by the live webcam; see **Live physical drone detection** above. Factory-AIoT playback of the new overlay remains unverified. The earlier launcher was still running the previous NanoDet build and holding the webcam and stream at the time of this section, so a restart was required before live validation.

## Live NanoDet and offline drone photos — December 2, 2026

- The live 1280×720 local preview rendered a red chair with a box and **CHAIR 49%** at 06:56:31 UTC. The Factory-AIoT Detechtion widget showed the same chair with a box and **CHAIR 48%** on a later frame. A controlled cup input verified that the renderer received NanoDet's `(x, y, width, height)` of `(354, 21, 522, 613)` and displayed the model score `0.620934` as **62%**. The preview and RTSP encoder receive the same annotated frames.
- A later ten-second publisher spot check showed 24.0 capture FPS, 23.98 camera encoder FPS and 14.99 radar encoder FPS, with zero additional reconnects. The latest NanoDet inference took 19.32 ms on the separate recognition worker. Relay readiness was false. The running launcher was left active and streaming settings and radar code were preserved.
- Offline CLIP ran on CPU with local, SHA-256-verified assets in roughly 38–51 ms of model inference per photo. These test inputs were public fixtures and a local negative control. The seven user photographs were unavailable in this workspace and were not tested.

| Offline fixture | Highest-ranked description | Top relative score | Combined drone score |
| --- | --- | ---: | ---: |
| FPV racing quadcopter by Clicklabs | Camera drone (wrong subtype) | 70.7% | 82.9% |
| Racing drone lineup by Dmyers86 | FPV drone | 78.8% | 99.0% |
| Coffee photo | Other object or scene | 86.5% | 3.4% |

The scores compare the four candidate descriptions and are uncalibrated. The batch JSON is in `runtime/drone-photo-validation.json`. The setup command verified installed dependencies and local asset hashes with package-index access disabled. The invalid-input check processed a valid photo, rejected a non-image, and returned exit code 1. All four project regressions and `pip check` passed. [FPV Quadrocopter.jpg](https://commons.wikimedia.org/wiki/File:FPV_Quadrocopter.jpg) · [Actual Race Drones.jpg](https://commons.wikimedia.org/wiki/File:Actual_Race_Drones.jpg)

## Video performance optimization

The workshop retains a 720p/24 FPS webcam target and an independent 15 FPS simulated radar. In two simultaneous 28-second local encode/decode runs, the production H.264 encoder sent a 720p moving fixture and the actual radar renderer to separate loopback FFmpeg decoders.

| Local input | Decoded FPS | Frame ready → encoder input median / p95 | Frame ready → local decode median / p95 |
| --- | ---: | ---: | ---: |
| 720p fixture, 24 FPS target | 24.001 | 1.37 / 1.96 ms | 47.39 / 50.60 ms |
| Radar alongside 24 FPS fixture | 14.999 | 0.59 / 0.87 ms | 69.61 / 70.98 ms |
| 720p fixture, 30 FPS target | 29.999 | 1.16 / 1.62 ms | 38.62 / 41.31 ms |
| Radar alongside 30 FPS fixture | 15.001 | 0.54 / 0.95 ms | 69.33 / 71.60 ms |

All four sender runs reported zero writer queue drops and zero FFmpeg drop or duplicate increments. The latency marker was timed in the local producer and after complete decoded output. The measurement excludes the camera sensor, remote transport, and browser display. The previous live launcher held the webcam lock throughout this check, so the updated DirectShow capture path and its physical-camera frame rate remain unverified.

All four existing regressions passed. The annotated loopback check decoded 60 frames and verified optional cup recognition. A simulated encoder exit verified automatic background replacement and tunnel reuse. The asynchronous preview worker wrote and decoded a 1280×720 JPEG. Existing stream paths, workshop replay, and ESP32 and relay settings were preserved.

## Final 30-minute High-quality endurance — December 2, 2026

**Failed. Streaming integration remains unvalidated.** The measured window was 03:53:16.404–04:23:16.404 UTC. Both existing feeds were active at their configured targets of 720p/24 FPS for camera and 15 FPS for radar. Both widgets started in High on their original paths. The camera publisher reconnected twice and radar three times after FFmpeg broken pipes. Both recovered.

Chrome captured five camera and six radar WHEP session-creation POSTs returning HTTP 201 during the window, plus eleven cleanup DELETEs returning HTTP 404 with `session not found`. No source timeout appeared in the captured requests. Cloudflared logged zero DNS lookup failures. The retained browser samples recorded at least 18 ICE lookup errors, freezes on both feeds, and replacement peers. Both widgets were Live at the five- and ten-minute checks and after the run. Continuous visible playback failed. A browser automation timeout prevented complete decoded-frame coverage at the later checkpoints.

The [administrator report](FACTORY-AIOT-NETWORK-REPORT.md#final-30-minute-high-quality-endurance-test) contains the five-minute metrics, exact disconnect and recovery timestamps, and the limits of the Chrome capture.

## Live WHEP quality comparison — December 2, 2026

- Both original RTSP publishers ran through the existing launcher. During the browser comparison, 209 roughly one-second samples showed advancing frames and zero reconnects on both original paths. The camera recovered from one later reconnect outside the comparison window.
- Low initiated `/low/whep` POSTs at 03:34:20.766 UTC for radar and 03:34:20.767 UTC for camera. Both returned HTTP 201 and played. High requested the original path for radar at 03:37:06.742 UTC and camera at 03:46:12.198 UTC. Both returned HTTP 201 and played. The later camera High request fell outside the synchronized publisher sampling window.
- No source timeout was captured with both original publishers healthy. Cleanup DELETEs returned HTTP 404 with `session not found` during a quality switch and dashboard departure. The earlier camera HTTP 400 source timeout remains a separate event. Exact timestamps, response details and evidence paths are in the [administrator report](FACTORY-AIOT-NETWORK-REPORT.md#live-comparison-of-low-and-original-quality).

## Network stability diagnostics — December 2, 2026

| Check | Measured result |
| --- | --- |
| Windows DNS | Wi-Fi 3 used DHCP and gateway DNS at `192.168.18.1`. The Cloudflare Access RTSP, WebRTC and dashboard hostnames each answered 5/5 A and 5/5 AAAA queries. Direct comparison queries to the gateway and `1.1.1.1` also resolved all three names. |
| Latency and loss | In parallel 61-probe ICMP samples from 10:07:52 to 10:08:53 ICT, the gateway lost 0 replies at 2 ms mean RTT. Cloudflare `1.1.1.1` lost 2 replies at 52 ms mean. Each service hostname lost 1 reply at 50 ms mean. The historical logs show a different private source subnet, so these samples describe the morning path. |
| HTTPS and WHEP | All 15 HTTPS root probes returned a response in 240–340 ms over HTTP/1.1. RTSP and dashboard returned 200 and the WebRTC root returned 404. Unauthenticated GET and OPTIONS probes of the configured WebRTC routes returned 401 with the MediaMTX Basic challenge. The historical signed-in WHEP POST 400/401, OPTIONS 401, DELETE 404, and HTTP/2 errors still need timestamp-matched browser and service logs. |
| Publisher timing | On December 1 at 23:52:32 ICT (16:52:32 UTC), both cloudflared clients reported a DNS lookup failure and both FFmpeg processes exited. Of 62 webcam retries, 11 had a radar retry within 1 second, 24 within 5 seconds, and 52 within 30 seconds. Radar logged 60 retries. The paired final interruption at 00:27:10 ICT was excluded. Other cloudflared records include TCP resets, EOFs and connect timeouts. |
| WebRTC correlation and verification | Earlier Chrome captures showed both peers replaced during a 600.641-second RTSP window with zero publisher reconnects. Available WHEP records lack the per-request timestamps needed to correlate them with later publisher retries. No fix was confirmed and the publishers were inactive during the morning checks. Post-fix verification of both widgets remains pending. |

The [Factory-AIoT administrator report](FACTORY-AIOT-NETWORK-REPORT.md) contains the UTC event timeline, endpoint measurements and the requested server-side correlations.

## WebRTC playback follow-up — December 2, 2026

- **Chrome receiver statistics.** During the earlier healthy RTSP window, Factory-AIoT replaced both WebRTC peers while the upstream encoders and tunnels stayed active. The earlier peer pair showed ICE `completed` and DTLS `connected`. Replacement peers reached ICE `connected` after `checking`. Each peer in the last captured pair reported six candidate errors with code 701. Two were STUN host lookups and four were TURN host lookups. Both peers still connected and decoded video. The dumps retained the replacement peers, so they could not show the terminating transition of the earlier peers. The last shared decode span was 76.542 seconds at 23.76 FPS webcam and 14.93 FPS radar, with five reported freezes per feed. [WebRTC ICE error reference](https://developer.mozilla.org/en-US/docs/Web/API/RTCPeerConnectionIceErrorEvent)
- **Chrome console.** On the signed-in God eye dashboard, Chrome reported WHEP `POST` failures with HTTP 400 and 401, `OPTIONS` with HTTP 401, and WHEP session `DELETE` with HTTP 404. WHEP requests also reported HTTP/2 protocol errors and timeouts. A separate request to the dashboard's `/version.json` timed out. The console established which HTTP operations failed. It did not establish why the upstream service rejected them or whether the DELETE 404 was cleanup after the session had expired. Chrome's Network panel could not be inspected further after computer-use approval timed out, so response bodies and precise request ordering remain unavailable. [MediaMTX WebRTC playback documentation](https://mediamtx.org/docs/read/webrtc)
- **Current publishing interruptions.** The earlier 600.641-second dual-publisher pass remains valid for that window. During this follow-up the running publishers also began reconnecting, so the present outage could not be isolated to playback by holding RTSP steady. Cloudflared logged TCP resets while reaching the RTSP hostname over HTTPS. FFmpeg logged RTSP muxer broken pipes and the watchdog recorded missing frame progress. At the last sample the webcam and radar had accumulated 59 and 57 reconnects respectively. Both had resumed publishing, but a fresh uninterrupted ten-minute playback window was not verified.
- **Attribution.** The evidence establishes intermittent network or tunnel failures and WHEP signaling or session errors. It does not establish which component initiated the earlier peer replacements during steady RTSP. A browser-only decoder defect is insufficient to explain the HTTP and tunnel failures. Distinguishing Factory-AIoT authentication or retry behavior from MediaMTX session closure and the intervening network requires timestamp-matched WHEP response details and service-side logs. [MediaMTX logging documentation](https://mediamtx.org/docs/features/logging)

Only this validation record was changed. The configured 720p/24 FPS webcam and independent 15 FPS radar, stream paths, credentials, ESP32 firmware, and disabled relay arming were preserved.

## Final stabilization

| Check | Observed result |
| --- | --- |
| Dual Factory-AIoT RTSP publishing | 600.641 seconds of advancing webcam and radar frames across 595 valid samples, using the same encoder and tunnel for each feed. The webcam advanced 14,436 frames (24.03 FPS across the window) and radar advanced 8,702 frames (14.49 FPS). Both reported zero RTSP reconnects, FFmpeg drops, or FFmpeg duplicates. The webcam writer's drop counter held at 308, and the radar writer's counter rose from 78 to 281. Writer drops happen before FFmpeg. |
| Signed-in WebRTC playback | Both cards played, but the browser did not pass the uninterrupted ten-minute check. The radar briefly showed Connecting during the first check, and a repeat diagnostic showed both WebRTC peer connections had been replaced again while the same RTSP publishers continued. Chrome's adaptive view decoded the webcam at 640x360 and radar at 480x360. The final 76.542-second overlap decoded an average of 23.76 webcam FPS and 14.93 radar FPS. Chrome recorded five freezes per feed in that interval. |
| Encoder and tunnel diagnosis | Neither publisher logged an encoder failure during the measured RTSP window. Earlier cloudflared logs showed intermittent DNS failures for `iot-rtsp.kh-drdc.com` at the same times FFmpeg reported broken pipe or invalid input and retried. A new Windows DNS probe returned A and AAAA records. The browser reconnect during this test did not coincide with a publisher restart. |
| Updated radar pacing and webcam HUD | The monotonic radar clock passed a 29.391-second isolated RTSP check at 15.01 encoder FPS, with zero queue drops or reconnects. The 720p HUD rendered with larger source, frame rate, stream state, and UTC text. The camera loopback decoded 60 frames and all four existing Python regressions passed. The updated code is staged for the next normal launch. |
| Legacy Textbox and safeguards | The signed-in editor offered move and resize controls plus Save and Cancel. It exposed no layout-only detach. Widget 83 and its MQTT topic were left intact. The workshop uses no ultrasonic data, ordinary-object recognition remains optional, and the prerecorded Ingenuity replay remains labeled. ESP32 firmware was not modified and relay arming remains disabled. |

Publisher samples are in `runtime/dual-stabilization.json`. Sanitized browser counters are in `runtime/webrtc-dual-stabilization-summary.json`. The peer replacements occurred downstream of the unchanged RTSP publishers. The observations do not isolate a browser, network, or Factory-AIoT playback-service cause.

## Drone-focused workshop integration

| Check | Observed result |
| --- | --- |
| Signed-in God eye camera | Widget 82, Detechtion, displayed actual live video carrying the GODEYE AI 24.0 FPS HUD after an earlier Connecting state. A later page reload again showed Connecting. This confirms playback during the existing authenticated session and leaves playback continuity unverified. |
| Authenticated camera RTSP and automatic recovery | The existing publisher recovered without intervention. After its last logged DNS failure at 22:23:51 local time, the next encoder reported its first frame at 22:23:56. The same encoder and tunnel reached 28,378 frames and 1,186.17 seconds of encoded media at 23.92 FPS and 1x speed. Its encoder counters showed zero drops and duplicates. The accumulated service counters showed 315 capture skips, 60 queue drops in the current encoder session, and 120 earlier RTSP reconnects. |
| Cloudflare origin failure | Cloudflared logged `lookup iot-rtsp.kh-drdc.com: no such host` at the same times that FFmpeg failed. Windows returned A and AAAA answers in a later read-only check. The evidence identifies intermittent client-side resolution failures. The upstream reason for those failures remains open. The publisher now increases retry delays up to 30 seconds for transient failures and stops retrying on a 401. |
| Factory-AIoT radar setup | The widget catalog offered Live Camera, Video URL, Textbox, Telegram, Graph, and Map as receive-side types. Created the separate **SIMULATED RADAR** Live Camera on God eye and verified the platform's assigned path `factory.io/Kaine/skywatch_simulated_radar`. The legacy Textbox, widget 83, remains assigned to God eye. There was no unassigned option. A new destination dashboard requires separate device credentials. |
| Simulated radar RTSP | A temporary local RTSP receiver decoded 150 changing radar frames while the existing webcam publisher was active. The radar run reported 15.06 encoder FPS, zero queue drops, zero codec drops and duplicates, 8.38% CPU relative to one logical core, and 120.36 MiB mean summed working set for the test harness, encoder, and receiver. |
| Updated publisher recovery and cleanup | On loopback, the publisher resumed and sent at least 20 frames through a replacement encoder in 5.39 seconds after the encoder was stopped. With an FFmpeg listener standing in for the tunnel, it recovered in 8.59 seconds after the listener was stopped. The publisher shut down and released its loopback port. |
| Existing remote camera resources | A ten-second process-tree sample measured 181.66% CPU relative to one logical core and 1,626.60 MiB mean summed working set. This includes all sampled descendants and may count shared pages more than once. These figures are for the pre-existing session and exclude the separate radar loopback harness. |
| Local presentation and regressions | The existing local server served the updated workshop HTML, a live webcam JPEG, and the independent radar endpoint. OpenCV decoded all 66 replay frames. A JavaScript harness confirmed the hand-placed box follows the visible passes, disappears when Ingenuity leaves the frame, and runs alongside the independent radar animation. Four existing Python regressions passed, and the separate camera RTSP loopback decoded 60 frames. Relay readiness was false. |

The earlier authenticated launcher still held the webcam during these checks. A new dual-stream start requires the RTSP password in a masked prompt and release of the previous launcher. Remote radar publishing and signed-in playback, a continuous dual-stream run, and clean shutdown and restart of the updated launcher are pending. The optional NanoDet implementation, original `camera.py`, ESP32 firmware, and MQTT topics remain in place. The radar uses its own stream and no physical distance values.

## Final workshop build

The camera benchmark used one Integrated Webcam at 1280×720, the updated recognition pipeline and local H.264 encoding. Each profile ran for 18 seconds. CPU is the share of one logical core across the measured recognition and FFmpeg processes. Working set is the sum for those processes.

| Target FPS | Encoder FPS | Capture skips / queue drops / encoder drops | Mean CPU | Mean working set |
| ---: | ---: | ---: | ---: | ---: |
| 20 | 20.07 | 0 / 0 / 0 | 54.73% | 188.83 MiB |
| 24 | 23.97 | 0 / 0 / 0 | 65.15% | 189.42 MiB |
| 30 | 30.01 | 0 / 0 / 0 | 68.56% | 190.62 MiB |

24 FPS is the workshop default. It sustained the target in the short benchmark and retained more processing headroom than 30 FPS. A loopback RTSP receiver decoded 60 annotated frames using the updated sender and a controlled cup image. All four workstation regressions and JavaScript syntax checks passed. A live status and JPEG probe confirmed one FFmpeg webcam capture process alongside the RTSP encoder and a 960×540 preview.

The radar animation logic advanced for 600 simulated seconds in a Canvas test without broker or sensor data. The prerecorded Ingenuity segment is a 9.9-second 1280×720 H.264 asset served over HTTP. The local page labels it as prerecorded with an illustrative overlay and live detection off. Optional hardware is collapsed and unavailable distance is hidden. Firmware, relay arming and `camera.py` were preserved. [Ingenuity footage credit](https://science.nasa.gov/resource/mastcam-z-video-of-ingenuity-taking-off-and-landing/)

The Factory-AIoT public dashboard shell returned HTTP 200 and the direct player returned HTTP 401. The browser access host was unavailable. The signed-in widget 82 playback check and inspection or editing of widget 83 require an authorized browser session. The local animated radar remains the verified presentation surface.

### Final authenticated workshop attempt

The live validation ran to its 730-second limit. The longest uninterrupted advancing publisher interval was **496.657 seconds**, so the 600-second live criterion failed. MQTT subscriptions were healthy in all 573 advancing-frame samples. The logs recorded RTSP broken pipes and Cloudflare origin connection failures. The camera supervisor retried five times and resumed publishing automatically. After the second observed broken pipe, it resumed in about 13 seconds. The planned forced encoder and tunnel recovery tests were gated on a passing ten-minute run and did not execute.

The live capture averaged 23.95 FPS. The last encoder reported 11,837 frames, 23.38 FPS, 1.00× speed, zero encoder drops and zero duplicates. The current capture counted 11 skipped input frames and the one-slot encoder queue counted 304 evictions. The launcher's sampled descendant tree averaged 135.18% of one logical CPU and 1,184.62 MiB summed working set, with a 1,638.36 MiB peak. These are process-tree figures and can include other descendants and shared pages. The 24 FPS bench profile measured 65.15% of one core and 189.42 MiB for recognition and FFmpeg only.

The launcher returned to local recognition with authenticated MQTT, relay readiness false, and no listener on port 18554. The entire replay asset decoded successfully through the local HTTP route. Raw evidence is in `runtime/live-validation.json`, `runtime/workshop-stream-events.log`, and `runtime/camera-720p-20.json` through `runtime/camera-720p-30.json`.

## Final communication validation

### Local recognition and authenticated sensor telemetry

The observer polled the local dashboard for 610.125 seconds starting at 09:12:13 UTC, with no HTTP errors. The longest poll gap was 0.297 seconds. The existing authenticated Factory-AIoT subscriptions carried 179 distinct sensor arrivals on the configured `factory.io/Kaine/esp32_ultrasonic` path. Median arrival spacing was 2.016 seconds, with an overall rate of 0.293 Hz including a 248.953-second arrival gap. Gap analysis estimated 125 missing nominal slots. The QoS 0 payload has no sequence counter, so the estimate cannot distinguish an unpublished slot from a lost message.

The dashboard detected stale ESP32 status at 306.047 seconds, 8.047 seconds after the last sensor arrival, and restored it at 547.031 seconds while its own MQTT session and local recognition stayed active. The cause of this observed interruption was unspecified. This capture did not demonstrate uninterrupted sensor telemetry. Cross-clock sample-to-dashboard latency was an **estimate**, with median 1,726 ms and p95 2,251 ms. It includes firmware sampling and publish scheduling, timestamp error, broker transit, and the dashboard's clock.

In 120 process-tree samples the mean CPU use was 68.04% of one logical core, about 2.13% of 32-core logical capacity. Aggregate working set averaged 226.63 MiB and peaked at 233.45 MiB. Local recognition averaged 26.21 FPS. The four application regressions also passed, including stale-device handling.

The stream contained both `no_echo` and `ok` sensor statuses. A 23-second passive COM9 check and the dashboard each observed seven `ok` and four `no_echo` statuses. The `ok` values were excluded as physical distance validation because the requested disconnected wiring state was unconfirmed. Relay readiness stayed false. Detailed measurements are in `runtime/communication-local.json`.

### Authenticated annotated RTSP with concurrent MQTT

- The Live launcher accepted credentials through masked prompts. FFmpeg published to the existing Factory-AIoT RTSP path while the dashboard's authenticated MQTT session stayed Online. At the final live probe, the same FFmpeg and cloudflared PIDs were active, retries were zero, and the encoder reported 14,971 frames, 627.8 seconds of media, 23.85 FPS, 1.00× speed, 1,938 encoder drops, and zero duplicates. Recognition reported 1,929 skipped input frames, a separate counter.
- The joint observer ran 610.125 seconds. Its strict longest series of advancing frame samples was 594.015 seconds because the dashboard marked vision telemetry briefly stale near startup. A tail probe confirmed the same publisher pair and advancing counters approximately 611.73 seconds after that stale interval ended. This verifies more than ten minutes of publisher runtime and encoded media. Browser playback continuity was outside this evidence.
- The observer counted 284 distinct sensor arrivals at an overall 0.465 Hz. Median spacing was 2.016 seconds, the largest gap was 28.141 seconds, and gap analysis estimated 34 missing slots. ESP32 was stale for 20.296 seconds in this run while camera publishing and the dashboard's broker connection continued. Estimated sample-to-dashboard delay was 1,594 ms median and 3,786 ms p95. Uninterrupted ESP32 telemetry remained unverified. Mixed sensor statuses were excluded from distance validation.
- Mean process-tree CPU use was 111.08% of one logical core, about 3.47% of the machine's 32 logical CPUs. The 95th percentile was 130.13% of one core. Summed process working set averaged 311.55 MiB and peaked at 328.49 MiB, including shared pages counted by each process. Recognition averaged 27.25 FPS while the encoder reached 23.85 FPS by the tail probe.
- Factory-AIoT dashboard HTML returned HTTP 200 and the direct WebRTC player returned HTTP 401 without playback credentials. Browser automation was unavailable. Signed-in playback in widget 82 remains unverified. A passive COM9 monitor after the short ESP32 outage observed 49 serial sensor lines and no logged reset or reconnect during its window. No approved, controlled board-only radio interruption was performed while powered, so the spontaneous outages cannot stand in for that test.

The bounded Live launcher exited 0 and released port 18554. The dashboard returned to local recognition with MQTT and ESP32 Online and relay readiness false. Evidence is in `runtime/communication-remote.json`, `runtime/communication-remote-tail.json`, and `runtime/communication-passive-outage.json`. No router, firmware, camera, dashboard design, or Factory-AIoT path changes were made.

## NVS-only reset and Wi-Fi recovery

- The operator approved using the laptop's Wi-Fi and clearing NVS on COM9. The deployed partition table matched the build. The verified NVS range was `0x9000–0xEFFF` (size `0x6000`). Only this range was erased. Readback confirmed all bytes were erased and the partition table was unchanged before resetting the board.
- Secure USB provisioning selected the laptop's connected SSID without displaying it. The operator entered the Wi-Fi and MQTT passwords through masked prompts. The board acknowledged provisioning and the tool exited 0.
- The dashboard reported MQTT Online with active subscriptions and ESP32 Online. It received a physical-board telemetry payload with `sensor_status=no_echo` and `distance_cm=null`. Relay readiness was false.
- During a controlled COM9 reset, ESP32 changed to Offline while the dashboard's MQTT connection stayed Online. After reset release, serial logs confirmed Wi-Fi association, IPv4 assignment at 2.83 seconds, and authenticated Factory-AIoT MQTT at 9.91 seconds. Dashboard telemetry resumed at 10.55 seconds without manual intervention. This test measured automatic recovery after a reset. A Wi-Fi interruption while the ESP32 remains powered was not exercised.
- The application, bootloader, router settings, camera source, and dashboard code were preserved. The HC-SR04 and relay remained disconnected. Recovery timings are recorded in `runtime/esp32-reprovision-restart.json`.

## ESP32 Wi-Fi troubleshooting

- Windows showed the laptop connected on **2.4 GHz, channel 6, WPA2-Personal with CCMP**, using 802.11ax. A nearby-network scan succeeded and detected the laptop's current access point.
- The board's deployed NVS partition matched the build layout. A read-only, in-memory check validated the GODEYE AI SSID, Wi-Fi password and MQTT password records for integrity and expected format. The saved SSID differed from the laptop's active network and did not appear in the laptop scan. The check emitted only booleans and matching AP metadata. No SSID or credential was printed or saved to project files. The firmware booted past provisioning and initialized station mode. The check does not establish that the Wi-Fi password is correct.
- One 32-second COM9 capture recorded a GODEYE AI boot, station initialization, 16 disconnected-sensor `no_echo` samples and seven MQTT connection failures. It captured no Wi-Fi association, numeric disconnect reason, IPv4 assignment, panic or board MQTT login. The laptop scan indicates the saved network may be unavailable, but does not establish what the ESP32 radio can discover. A DHCP failure cannot be diagnosed without evidence of association.
- The existing handler clears network state on station disconnect or lost IPv4. The main loop requests Wi-Fi connection every five seconds until an IPv4 event sets the state, and ESP-MQTT is configured to retry separately. The deployed firmware does not log the Wi-Fi disconnection event's reason field. Reference codes include 201 for no AP found, 202 for authentication failure, 203 for association failure, 204 for handshake timeout, and 210–212 for AP exclusion by security, authentication threshold, or signal strength. None of these codes was observed. [ESP-IDF Wi-Fi reason codes](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32/api-guides/wifi.html#wi-fi-reason-code)
- Dashboard MQTT and subscriptions remained healthy. ESP32 remained Offline, no sensor payload arrived, and relay readiness remained false. No firmware, NVS settings, router configuration, camera source or dashboard source was changed. Reprovisioning awaits confirmation of the intended network and approval to clear the NVS settings partition if needed.

## Wi-Fi and authenticated MQTT integration

| Check | Observed result |
| --- | --- |
| USB provisioning on COM9 | The operator entered credentials in local masked prompts. The provisioner received the board's NVS acknowledgement and exited 0. The board subsequently booted without advertising initial provisioning. No credentials were printed or written to project files. |
| Board Wi-Fi and MQTT | Two filtered serial checks observed the GODEYE AI boot, station-mode initialization, and a connection-open failure. No Wi-Fi association transition, IPv4 lease, or board MQTT authentication was observed. The failure reason is not yet established. |
| Authenticated dashboard MQTT | Relaunched with `start.ps1 -Mode Local -ConnectMqtt` after separate masked password entry. The local API changed from MQTT Offline to Online and recorded `MQTT connected` and `MQTT topics subscribed`. |
| Board and sensor panel | ESP32 stayed Offline and the dashboard had no sensor payload. The disconnected HC-SR04 reported `distance_cm=null sensor_status=no_echo` on USB. Relay readiness remained false. |
| Reconnection | Board-level Wi-Fi and MQTT failover require an initial successful Wi-Fi connection and remain unverified. Previous loopback MQTT reconnect evidence is recorded below. |

Camera and dashboard source and design were preserved. The ESP32 was not reflashed. Sanitized serial evidence is in `runtime/firmware-network-boot.log` and `runtime/firmware-network-diagnostic.log`.

## USB-only flash and boot verification

- The operator approved flashing the compiled firmware to COM9. The USB serial adapter still enumerates as `USB-SERIAL CH340 (COM9)`.
- The application SHA-256 matches the documented ESP-IDF build. Esptool verified the application image checksum and embedded validation hash. The bootloader and partition table were present, the flash plan targets 4 MB, and the generated header leaves relay arming disabled.
- The new `provision.py --port COM9 --check` mode passed a mock-port test. It sends the status probe without prompting for or transmitting a password. All four workstation regressions passed again.
- The operator confirmed that only USB was connected. ESP-IDF flashed COM9 successfully. Esptool verified hashes for the bootloader, application, and partition table, then reset the board. The flash command wrote those three regions without issuing a full-chip erase.
- At 115200 baud the board reported project `skywatch_bench`, version 1, running on ESP-IDF v5.4.4. It reported `distance_cm=null sensor_status=no_echo`, as expected with the HC-SR04 disconnected. The serial monitor observed the initial provisioning marker and the board replied to a fresh USB status probe. A second check using `provision.py --port COM9 --check` also passed. Neither check sent credentials.
- The local dashboard API responded with MQTT and ESP32 offline, no sensor reading, and relay readiness false. The runner has no Wi-Fi or MQTT credentials. Credential provisioning and authenticated MQTT remain pending. Physical distance and relay operation were outside this USB-only check.

## Physical hardware integration

The operator confirmed the local dashboard’s live webcam recognition, bounding boxes, FPS display, and simulated radar. The dashboard implementation, web assets, camera service, Factory-AIoT hostnames, and existing topic and stream strings were preserved.

Windows detected `USB-SERIAL CH340 (COM9)`. The read-only esptool 4.14.0 probe identified an ESP32-D0WD-V3 rev. 3.1 with 4 MB of flash. The bench configuration targets `esp32` with HC-SR04 TRIG on GPIO 25 and divided ECHO on GPIO 26. GPIO 27 is reserved and relay arming is disabled. The firmware reports sensor status on USB before Wi-Fi/MQTT provisioning. The USB provisioner accepts masked input or an approved environment source and uses no secret files. A mock USB peer verified that it probes before sending credentials, waits for an acknowledgement, and keeps dummy credentials out of output.

ESP-IDF v5.4.4 built the application, bootloader, and partition table successfully. The application is 970,928 bytes, leaving 77,648 bytes in its factory app partition. Its SHA-256 is `63BFA3D42AC89288A5860A585606B62D8B315653DA37169D98A844D3D5B5D7A0`. The generated configuration confirmed secure MQTT WebSockets, the three GPIO assignments, and disabled relay arming. The generated flash plan lists the bootloader at `0x1000`, partition table at `0x8000`, and application at `0x10000`. See `firmware/build/flash_args` and `runtime/firmware-build.log`.

The four workstation regressions passed, 12 Python files compiled, and JavaScript syntax validation passed. The new local MQTT mode rejected a missing credential before launching, and the existing MQTT loopback test passed. The subsequent USB-only flash and boot results are recorded above. No authenticated Factory-AIoT session, physical distance, dashboard sensor reading, or relay behavior was verified.

## Final integration on December 1, 2026

| Check | Result |
| --- | --- |
| Unified launcher | `start.ps1 -Mode Local` loaded Python dependencies and DirectShow, started the loopback dashboard, and waited for a fresh webcam JPEG. Status reported 29.56 FPS and a TV detection during the bounded run. The launch used one FFmpeg capture process. |
| Dashboard HTTP | The annotation preview returned HTTP 200 as `image/jpeg`. Status reported recognition, measured FPS, uptime and events. MQTT and the ESP32 showed offline, the physical distance was empty, and relay readiness was false. The favicon route returned HTTP 204. |
| Duplicate startup protection | A second launcher was rejected on a different dashboard port, and a standalone recognition command was denied the webcam lock. A separate test listener on port 18554 prevented launcher startup. |
| Cleanup | The bounded launcher returned exit 0. Neither managed port was listening afterward. There were no remaining FFmpeg or cloudflared processes and no preview JPEG. |
| Regression and source check | Four Python tests passed, the loopback annotated RTSP check decoded 60 frames, all 11 Python files compiled and JavaScript syntax validation passed. The original `camera.py` hash shown below still matches. |
| Credentials and authentication | Noninteractive Live startup rejected the missing RTSP secret before launching either service. Local mode used neither remote password. The direct player again returned HTTP 401 with `Basic realm="mediamtx"`. |

Browser automation was unavailable during this pass. The operator later confirmed the recognition overlay and radar visualization. Responsive layout and developer-console checks remain unreported. Authenticated Factory-AIoT publishing, the ten-minute remote soak, remote latency and failover, broker authentication, and widgets 82 and 83 are pending.

## Confirmed on December 1, 2026

| Check | Result |
| --- | --- |
| Original service preserved | `camera.py` SHA-256 remained `C913811D89F14EAFBA4B837F867B6527ED3B7946A0D5683B9002906F20FC19A6`. |
| Camera-only local soak | Integrated Webcam → FFmpeg/libx264 → local null output. 18,000 output frames over 600.000 seconds of media and 601.322 seconds wall time. Reported 30.00 FPS, 1.00× speed, 10 dropped frames, and 8 duplicated frames. One FFmpeg process ran to exit 0 with an empty error log. |
| Local encoder CPU | 344.531 CPU seconds, or 57.30% of one logical core on average. This is about 1.79% of the 32-logical-processor capacity. |
| Earlier authenticated camera-only publishing | FFmpeg reported published frames. It recovered after a forced FFmpeg exit using the same tunnel and after a forced cloudflared exit using a replacement tunnel. Controlled shutdown stopped both children and released port 18554. |
| NanoDet inference | The scikit-image coffee fixture produced a cup detection on all 60 frames. Median 55.41 ms, 95th percentile 96.71 ms, mean throughput 16.79 FPS. This is a repeated-image CPU benchmark, not an accuracy study. |
| Integrated live recognition | A 110-second run ended at 29.74 application FPS and 16.75 ms for the last sampled inference, with 26 captured frames skipped by the latest-frame queue and zero retries. An immediate eight-second restart ended at 30.00 FPS, 16.51 ms for the last sampled inference, zero skipped frames and zero retries. The preview file was removed on shutdown. |
| Local annotated RTSP | The production annotated encoder sent a controlled image through RTSP to a loopback FFmpeg receiver. The receiver decoded 60 frames, and the sender reported frame progress. No webcam or Factory-AIoT credentials were required for this test. |
| Dashboard HTTP and live preview | The loopback server returned HTTP 200 for the dashboard and status API, and an image/jpeg response of 32,511 bytes while the webcam was running. Automated checks covered asset routes, origin validation, invalid requests and relay-offline rejection. |
| MQTT reconnect and manual feedback | Paho reconnected in 1.000–1.032 s across two runs with a test peer on loopback after its first connection was closed. The dashboard cleared disconnected state, blocked relay commands offline, resubscribed, and received simulated ON and OFF acknowledgements in 0.31–0.93 ms. A stale sensor and stale device were cleared, and an acknowledgement for another device session was ignored. |
| Hosted MQTT WebSocket upgrade | The configured TLS endpoint at path `/` returned HTTP 101 and negotiated the `mqtt` WebSocket subprotocol. No MQTT login or publication was attempted. |
| Setup and dependency checks | The workspace setup script completed, the downloaded NanoDet model matched its SHA-256, `pip check` reported no broken requirements, the JavaScript parsed, and all four automated tests passed. |
| Credential check | The project directory has no Git metadata, and there is no literal authenticated RTSP URL or private key in the project source scan. Runtime files are ignored by `.gitignore`. Neither RTSP nor MQTT password was available in the runner environment during this phase. |

Local raw metrics are in `runtime/local-soak.progress`, `runtime/local-soak-cpu.csv`, `runtime/local-soak.errors`, and `runtime/inference-benchmark.json`. The recognition status file is overwritten on subsequent runs.

## Pending checks

| Check | Dependency |
| --- | --- |
| Direct WebRTC playback and dashboard 13 widget 82 | The dashboard shell returned HTTP 200. The direct player redirected to its trailing-slash path and returned HTTP 401 with a MediaMTX Basic authentication challenge. Confirm in an authenticated browser while the stream is live. Browser automation was unavailable in this session. |
| Continuous live RTSP publishing for ten minutes | Provide `SKYWATCH_RTSP_PASSWORD` to the runner and ensure the test owns the webcam and port 18554. Run the soak harness and verify a clean live restart. The local soak measured capture and encoding only. |
| Annotated publishing on Factory-AIoT | The local RTSP receiver passed. Verify the real tunnel, exact stream path, remote playback, and annotated service reconnection after credentials are loaded. |
| Factory-AIoT WSS and topic ACLs | Provide the broker credential and verify the existing sensor topic and three project-added MQTT topics. The loopback MQTT test used TCP and did not exercise the production WSS/TLS transport. |
| ESP32 physical acceptance | The ESP-IDF build, flash, boot, and USB handshake passed. Sensor commissioning awaits the divider and wiring verification. Relay input voltage and polarity must be verified before arming. Physical sensor accuracy, relay state and communication-loss behavior remain unverified. |
| Browser interaction | The dashboard HTML, JS parsing, HTTP and preview endpoints were tested. Visual layout, radar controls and preview playback were not observed in an automated browser session. |
| End-to-end latency | Bench inference and loopback MQTT acknowledgement timings are recorded above. Hosted WebRTC latency and physical sensor-to-dashboard and relay-to-indicator latency require the live services and bench hardware. |

To rerun the controlled-image RTSP check, download the [scikit-image coffee fixture](https://raw.githubusercontent.com/scikit-image/scikit-image/v0.24.0/skimage/data/coffee.png) to `runtime/coffee.png` and run `python -B test_annotated_rtsp.py runtime/coffee.png` from the workspace virtual environment. It opens a temporary loopback port and does not use the webcam.
## Final AI and streaming follow-up

- The installed NanoDet ONNX file matched the setup SHA-256. OpenCV Zoo publishes 80 COCO labels for this model. GODEYE AI enables bottle, cup, chair, TV, laptop, mouse, keyboard, cell phone, book, scissors, teddy bear, and toothbrush. The model has no drone class. The existing labels and detection thresholds were preserved. [OpenCV Zoo NanoDet class list](https://huggingface.co/opencv/opencv_zoo/blob/main/models/object_detection_nanodet/demo.py#L115)
- NanoDet detected a cup on 60 of 60 repetitions of the coffee image. It returned zero enabled-class detections in the first 60 frames of the Ingenuity clip. FFmpeg decoded the entire replay, and the local dashboard served it with the prerecorded and live-detection-off labels. The standalone simulated radar advanced, paused, and resumed in a JavaScript harness with no camera or telemetry APIs.
- The camera uses a mild software gamma lift and luma sharpening. The local JPEG preview retains 1280×720, and camera annotations use larger, higher-contrast text. In the 45-second webcam-to-local-encoder run, the last telemetry sample reported 24.0 application FPS, 24.02 encoder FPS, one-times encoding speed, zero skipped capture frames, zero writer queue drops, zero encoder duplicates or drops, and zero capture retries. The normal launcher served a decoded 1280×720 JPEG and exited cleanly. The local API reported no sensor data and relay readiness false.
- Earlier remote logs recorded RTSP broken pipes and Cloudflare origin connection failures while webcam capture continued. The publisher now logs the disconnect reason, retries the encoder once on a live tunnel, and replaces the tunnel after a repeat failure. A mocked recovery check covered tunnel reuse, tunnel replacement, credential redaction, and terminal 401 handling. An independent loopback RTSP receiver decoded 60 annotated frames. All four existing Python regressions passed.
- The signed-in Factory-AIoT dashboard showed the Detechtion camera card on the expected stream path and displayed “Connecting to camera...” with playback unavailable. The direct player returned HTTP 401 without credentials. The runner had no publishing password. Live widget 82 playback, remote 720p/24 stability, and the underlying cause of the earlier Cloudflare origin failures remain open.


## Detector fine-tuning on December 4, 2026

The CUDA environment was installed with `uv`: `torch 2.6.0+cu124`, `torchvision 0.21.0+cu124`, `ultralytics 8.4.226`, and ONNX Runtime 1.26.0 with the CUDA provider. `torch.cuda.is_available()` reported `True` on the RTX 4080 Laptop GPU.

`test.tar` was downloaded to its full 1,886,341,120 bytes and extracted to 21,660 images, 21,660 labels, and 22,464 boxes. The first experiment used a 6,000-image subset with a fresh 4,200/900/900 split. A 12-epoch 640 fine-tune from `drone-yolo11n-fresh-640.pt` reached mAP50 0.925 and mAP50-95 0.594 on the 900-image held-out slice; the setup baseline scored mAP50 0.172/0.169 and mAP50-95 0.067/0.0585 at 480/640. The fine-tuned 480 export scored mAP50 0.911 and mAP50-95 0.585.

| Model | Input | Precision | Recall | mAP50 | mAP50-95 |
| --- | --- | --- | --- | --- | --- |
| baseline `drone-yolo11n-480.onnx` | 480 | 0.462 | 0.206 | 0.172 | 0.067 |
| baseline `yolo11n-drone-640.onnx` | 640 | 0.376 | 0.203 | 0.169 | 0.0585 |
| fine-tuned, no negatives | 480 | 0.933 | 0.874 | 0.911 | 0.585 |
| fine-tuned, no negatives | 640 | 0.925 | 0.890 | 0.925 | 0.594 |
| fine-tuned + 228 hard negatives | 480 | 0.933 | 0.874 | 0.911 | 0.585 |
| fine-tuned + 378 hard negatives | 480 | 0.937 | 0.869 | 0.910 | 0.588 |
| fine-tuned + 378 hard negatives | 640 | 0.936 | 0.883 | 0.921 | 0.599 |

On the three upstream clips (60 sampled frames each), the fine-tuned 480 model detected 93.3% of indoor, 100% of short, and 95.0% of outdoor frames. The fine-tuned 640 model detected 100%, 100%, and 95.0%. The baseline 480 detected 78.3%, 86.7%, and 16.7%; the baseline 640 detected 73.3%, 36.7%, and 10.0%.

The first fine-tuned export still fired on room background. 228 deduplicated webcam frames from `runtime/diag*` were added as empty-label hard negatives and trained for 4 more epochs at `lr0 0.001`. Two bounded 30-second webcam checks, one at 480 and one at 640, then recorded zero model-confirmed locks in the empty room. The earlier baseline run in the same scene recorded two false model-confirmed locks. Motion-only tracks still started and were labeled `MOTION`, which is the intended non-locking state. Both checks ended with `visible: false` and no publishing or playback.

A later 25-second launcher run through `start.ps1` exposed a persistent static false lock at the top-right of the room view, intermittently detected with confidence up to 0.665. The tracker also treated camera auto-exposure motion as drone motion. Two hardening changes now ignore motion during the first `SKYWATCH_TRACK_WARMUP_FRAMES` (default 8) frames and require motion on consecutive model ticks for any detection below `SKYWATCH_STATIC_CONFIDENCE`; 26 offline regressions pass. Another 150 deduplicated frames from `runtime/diag-run6` through `runtime/diag-run9` were added as empty-label negatives, and the model was trained for 4 more epochs at `lr0 0.0008`. The resulting 480 export scored precision 0.937, recall 0.869, mAP50 0.910, and mAP50-95 0.588; the 640 export scored 0.936, 0.883, 0.921, and 0.599. The extra negatives did not reduce the held-out slice score. On the three upstream clips, the final 480 export detected 86.7% of indoor, 100% of short, and 90.0% of outdoor frames; the 640 export detected 95.0%, 100%, and 88.3%.

Two further bounded 25-second launcher runs used the retrained exports in the empty room. The 480 run recorded five motion-only tracks, no model-sourced tracks, and zero locks. The 640 run recorded no detections, no tracks, and zero locks at 20.4 ms mean inference. Both ended with `visible: false`. No real drone or Factory-AIoT publishing was involved.

`start.ps1` now prefers `models/drone-yolo11n-finetuned-640.onnx`, then the 480 fine-tuned export, and otherwise falls back to the downloaded baseline. `-Model` selects another file, and the detector infers the 480/640 input size from the filename. The 26 offline regressions pass. The ONNX files remain local because `models/` is ignored and the training data license is non-commercial. These results come from a 900-image slice, not a full official test-split benchmark, and the webcam checks contained no real drone.
