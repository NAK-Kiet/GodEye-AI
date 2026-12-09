<h1 align="center">GODEYE AI</h1>

<p align="center"><strong>Computer vision research and video streaming on Windows</strong></p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.12-183348?style=flat-square" alt="Python 3.12">
  <img src="https://img.shields.io/badge/Vision-OpenCV%20%2B%20ONNX-183348?style=flat-square" alt="OpenCV and ONNX">
  <img src="https://img.shields.io/badge/Video-FFmpeg-183348?style=flat-square" alt="FFmpeg">
  <img src="https://img.shields.io/badge/Delivery-RTSP%20%2F%20WebRTC-183348?style=flat-square" alt="RTSP and WebRTC">
</p>

<p align="center">
  <a href="#architecture">Architecture</a> ·
  <a href="#measured-results">Measured results</a> ·
  <a href="#getting-started">Getting started</a> ·
  <a href="VALIDATION.md">Validation record</a> ·
  <a href="docs/reports/2026-12-09-engineering-maintenance.md">Dec 9 report</a> ·
  <a href="docs/reports/2026-12-08-daily-engineering-report.md">Dec 8 report</a>
</p>

## Overview

GODEYE AI is a research project for evaluating drone recognition and observing video delivery under real operating conditions. The Windows runtime captures from an integrated webcam and presents a branded HUD, stream telemetry, and recognition history on a local dashboard. It can publish the ordinary webcam feed and a separate simulated radar feed to Factory-AIoT. Offline tools evaluate exported detectors and classify local photos.

**Research objectives**

- Measure recognition errors on held-out images, including visually similar non-drone objects and near-duplicate frames.
- Measure local capture, RTSP publishing, and hosted playback separately so a healthy preview cannot mask a delivery problem.
- Exercise a second publishing pipeline with a repeatable simulated feed. Its sweep and markers are generated in software.

## Interface

![GODEYE AI desktop dashboard with synthetic camera and recognition-event data](docs/screenshots/dashboard-desktop.png)

<table>
  <tr>
    <th width="40%">Mobile dashboard</th>
    <th width="60%">Independent simulated radar</th>
  </tr>
  <tr>
    <td valign="top"><a href="docs/screenshots/dashboard-mobile.png"><img src="docs/screenshots/dashboard-mobile.png" width="240" alt="Single-column mobile dashboard"></a></td>
    <td valign="top"><a href="docs/screenshots/radar-simulated.png"><img src="docs/screenshots/radar-simulated.png" width="500" alt="Standalone simulated radar with sweep, range rings, and pause control"></a></td>
  </tr>
</table>

The desktop layout places the camera and recognition events side by side. Narrow screens use a single column. Both share the GODEYE AI wordmark, navy and cyan palette, and compact HUD readouts. HUD telemetry uses locally installed Consolas and Segoe UI faces when available, with an OpenCV vector-font fallback. Replay loading and buffering states keep native video controls clear, and HTTP byte-range responses support seeking. The illustrative **LOCKED** badge remains inside the labeled simulation area, and the radar caption states that its sweep and markers are unlinked from live recognition.

The screenshots are marked **SIMULATION PREVIEW** and include synthetic examples. The dashboard captures also show prerecorded Ingenuity footage. [HUD states](docs/screenshots/hud-render-check.png)

## AI detection

GODEYE AI runs a drone-only detection and tracking pipeline on the local webcam. It is research software: live accuracy, latency, and sustained throughput remain experimental, and a recognition event is not a certified identification.

### Pipeline

1. **Capture** — FFmpeg DirectShow delivers 1280×720 frames at the configured rate.
2. **Motion gate** — a small background-subtraction pass proposes candidate regions and compensates for whole-camera pan. Motion alone never creates a confirmed lock.
3. **ONNX detector** — a YOLO11 drone detector scores the frame. A motion-gated ROI zoom pass can re-run the model on magnified crops to recover distant drones.
4. **Temporal verification** — repeated model hits across frames, track warm-up, and static-candidate rules suppress one-frame false positives.
5. **Tracking and lock** — optical flow and box association keep each track alive. A track becomes `LOCKED` only after confirmation; unconfirmed tracks stay `VERIFYING`, and motion-only tracks are labeled `MOTION`.
6. **Telemetry** — the runtime writes `runtime/vision.json`, `runtime/preview.jpg`, and lock snapshots/clips to `runtime/detections/`. The dashboard polls this state for the live HUD, status fields, and recognition-event history.

Optional ROI zoom, whole-camera motion compensation, and the motion detector are enabled by default. Estimated range and bearing are derived from box size and horizontal field of view, so they are approximate and labeled unverified in the dashboard.

### Run live detection

Recognition is enabled by default. Start the local dashboard with the detector, then open `http://127.0.0.1:8765/`.

```powershell
# Default model selection: fine-tuned export when present, otherwise the 480 baseline
.\start.ps1 -Mode Local

# Explicit model
.\start.ps1 -Mode Local -Model models/drone-yolo11n-finetuned-640.onnx

# Bounded 30-second run and no browser window
.\start.ps1 -Mode Local -Model models/drone-yolo11n-finetuned-640.onnx -RunSeconds 30 -NoBrowser
```

Use `-NoRecognize` for a streaming-only session, or use `recognize.py --webcam-only` below for a detector-free HUD. Use Ctrl+C to stop the launcher before starting another camera service.

### Benchmark the detector

`recognize.py --benchmark` runs the detector on a local image or video and writes `runtime/inference-benchmark.json` with median/p95 inference time, inference FPS, and detection counts. Detection counts depend on whether the source contains the target class; use a drone clip if you need non-zero counts. On the validation workstation, 60 frames of the bundled Ingenuity clip measured 17.6 ms median and 18.7 ms p95 full-frame inference, about 56 inference FPS. That figure measures detector speed, not recognition accuracy.

```powershell
.\.venv\Scripts\python.exe -B recognize.py `
  --model models/drone-yolo11n-finetuned-640.onnx `
  --benchmark web/media/ingenuity.mp4 `
  --frames 60
```

### Run recognition without the dashboard

```powershell
# Webcam recognition for 30 seconds
.\.venv\Scripts\python.exe -B recognize.py --model models/drone-yolo11n-finetuned-640.onnx --seconds 30

# Live HUD only, detector disabled
.\.venv\Scripts\python.exe -B recognize.py --webcam-only --seconds 15
```

### Detection controls

The pipeline reads optional environment variables. Defaults are tuned for the research webcam setup; change one at a time and re-run the regression suite.

| Variable | Default | Effect |
| --- | ---: | --- |
| `SKYWATCH_DETECTION_THRESHOLD` | `0.12` | Full-frame detector confidence threshold |
| `SKYWATCH_START_CONFIDENCE` | `0.18` | Confidence needed to start a track |
| `SKYWATCH_STATIC_CONFIDENCE` | `0.60` | Confidence needed for a static candidate |
| `SKYWATCH_LOCK_CONFIDENCE` | `0.20` | Confidence needed to keep or reacquire a lock |
| `SKYWATCH_CONFIRM_HITS` | `2` | Model hits required before confirmation |
| `SKYWATCH_ROI_ZOOM` | `1` | Set `0` to disable motion-gated ROI zoom |
| `SKYWATCH_MOTION_DETECTOR` | `1` | Set `0` to disable the motion gate |
| `SKYWATCH_CAMERA_MOTION` | `1` | Set `0` to disable camera-pan compensation |
| `SKYWATCH_ROI_CONFIDENCE` | `0.25` | Confidence needed on a magnified ROI crop |

```powershell
$env:SKYWATCH_DETECTION_THRESHOLD = '0.15'
.\start.ps1 -Mode Local -Model models/drone-yolo11n-finetuned-640.onnx
Remove-Item Env:SKYWATCH_DETECTION_THRESHOLD
```

### Test the detection stack

```powershell
# All offline regressions, including vision, tracker, telemetry, and dashboard tests
.\.venv\Scripts\python.exe -B -m unittest discover

# Vision and tracker regressions only
.\.venv\Scripts\python.exe -B -m unittest test_skywatch.VisionTests -v

# HUD state renders (standby, starting, active; writes runtime/hud-render)
.\.venv\Scripts\python.exe runtime\hud-render-check.py
```

The offline recognition evaluation and its limitations are in [Measured results](#measured-results) and [VALIDATION.md](VALIDATION.md#corrected-leak-free-offline-accuracy).

## Architecture

```mermaid
graph TD
    subgraph Ordinary webcam streaming
        CAM["Integrated webcam"] --> CAP["FFmpeg DirectShow capture"]
        CAP --> HUD["GODEYE AI HUD"]
        HUD --> WE["Webcam H.264 encoder"]
        WE --> WT["Webcam tunnel · 18554"]
    end

    subgraph Offline computer vision research
        DATA["Labeled images and controls"] --> EVAL["ONNX detector evaluation"]
        EVAL --> REPORT["Metrics and dataset audit"]
        PHOTO["Local photos"] --> CLIP["CLIP photo classification"]
    end

    subgraph Independent simulation
        SIM["Generated radar sweep"] --> SE["Radar H.264 encoder"]
        SE --> ST["Radar tunnel · 18555"]
        MP4["Prerecorded Ingenuity MP4"]
    end

    HUD --> DASH["Loopback dashboard"]
    SIM --> DASH
    MP4 --> DASH
    WT --> RTSP["Factory-AIoT RTSP ingest"]
    ST --> RTSP
    RTSP --> WHEP["Separate WebRTC playback widgets"]
```

Optional live recognition adds inference and track labels to the webcam pipeline. The ordinary streaming measurements below used the HUD with inference disabled. The optional ESP32 bench integration sends sensor readings over MQTT/WSS and stays independent of both video publishers.

The dashboard retries transient `vision.json` read failures, retains the last valid status and event history, and marks active telemetry stale after five seconds. Encoder progress remains a separate signal from local preview availability.

### Technology stack

| Layer | Technology |
| --- | --- |
| Runtime and setup | Python 3.12, PowerShell, Windows DirectShow |
| Vision research | OpenCV, YOLO11n ONNX detector, optional CLIP photo classifier |
| Video delivery | FFmpeg, H.264, cloudflared, Factory-AIoT RTSP and WebRTC |
| Local interface | Python loopback HTTP service, HTML, CSS, JavaScript, Canvas |
| Optional bench | ESP-IDF, ESP-MQTT over WSS |

### Hardware

| Component | Role |
| --- | --- |
| Windows workstation and integrated webcam | 1280×720 local capture and ordinary webcam publishing |
| ESP32 DevKit V1 and HC-SR04 | Optional physical distance-sensing bench |
| Relay module and low-voltage indicator | Optional manual-only bench control. Relay arming is disabled by default. |

Use the [bench wiring and safety guide](firmware/README.md) before connecting the ultrasonic ECHO signal or relay. Verify the voltage divider before attaching ECHO. Keep the relay disconnected until input voltage, polarity, and reset behavior have been verified. The bench procedure uses a current-limited, low-voltage DC indicator.

## Measured results

### Streaming and interface

The two 30-minute streaming runs used **recognition disabled**. CPU is reported in logical-core equivalents. The authenticated run figures cover each publisher process tree.

| December 8, 2026 run | Mean FPS | Mean / peak CPU | Mean / peak memory | Drops | Reconnects / restarts |
| --- | ---: | ---: | ---: | --- | ---: |
| Local webcam, capture | 23.95 | 0.22 / 0.43 | 297.2 / 307.7 MB | 2 capture | 0 / 0 |
| Factory-AIoT webcam, encoder | 19.20 | 0.552 / 1.337 | 224.7 / 261.8 MiB | 8,637 before encoding | 0 / 0 |
| Factory-AIoT simulated radar, encoder | 15.00 | 0.077 / 0.212 | 123.6 / 134.4 MiB | 0 before encoding | 0 / 0 |

**The remote webcam failed endurance.** It initially published at 23.99 FPS, then averaged 6.74 FPS for the remainder of the run. Capturing locally still averaged 24.00 FPS, and the dashboard continued to show **STREAM ONLINE** while encoder progress stalled. The radar advanced in all 360 sampled intervals. The webcam bottleneck remains unresolved.

Factory-AIoT authentication recovered after both publishers previously received `ANNOUNCE 401 Unauthorized`. The operator confirmed hosted playback of both feeds after recovery. The cause of the earlier rejection is unconfirmed, and continuous hosted browser decoding was outside the endurance measurement.

**36 offline regression tests passed.** Headless Chrome verified the layout and interactions at seven widths from 320 to 1440 px. A separate loopback RTSP check decoded 60 annotated frames. [Streaming and regression evidence](VALIDATION.md)

### Offline recognition

| Evaluation | Result |
| --- | --- |
| 640 ONNX model on 1,553 filtered held-out drone images at confidence 0.25 | Precision **0.918**, recall **0.932**, F1 **0.925**, mean IoU **0.822**, **0.023** duplicate boxes/image |
| 2,216 non-drone controls, model only at confidence 0.25 | **3.8%** of images produced a detection |
| Same non-drone controls, offline exercise of the fusion and ROI pipeline at confidence 0.12 | **6.1%** of images produced a detection |

A December 9, 2026 rerun on the same leakage-filtered split and the 2,216 clean controls reproduced these figures (precision 0.918, recall 0.932, F1 0.925; 3.79% at 0.25 and 6.09% at 0.12). The positive set used an image-level split. A perceptual-hash audit excluded 613 of the original 2,166 images because they had near-duplicates in training or validation. Flight-level independence and performance on unseen environments remain unestablished. Negative-control rates describe images in the evaluation set; 1.7% is the clean COCO subset and airplane, bird, frisbee, and kite confusers remain higher. [Evaluation protocol and limitations](VALIDATION.md#corrected-leak-free-offline-accuracy)

### Validation status

| Status | Capability |
| --- | --- |
| Verified | Local 720p capture, responsive dashboard, replay seeking, and recognition-disabled radar publishing endurance |
| Observed by the operator | Signed-in playback of both hosted feeds after authentication recovered |
| Failed endurance | Remote webcam publishing over 30 minutes |
| Experimental | Live recognition and tracking, estimated range and bearing, and whole-photo classification. Live recognition accuracy, latency, and sustained throughput remain unverified. |

## Getting started

Install Python 3.12 and FFmpeg with DirectShow and libx264 support. Install cloudflared for hosted publishing. From the repository root, prepare the virtual environment and model, then start the local dashboard with recognition disabled.

```powershell
.\setup.ps1
.\start.ps1 -Mode Local -NoRecognize
```

Open the [local dashboard](http://127.0.0.1:8765/) or [standalone simulated radar](http://127.0.0.1:8765/radar). Use Ctrl+C to stop the launcher before starting another camera service. Recognition is enabled by default when `-NoRecognize` is omitted. Use `-Model <path>` to select an ONNX export and `-NoBrowser` to skip opening a browser.

### Publish to Factory-AIoT

```powershell
.\start.ps1 -Mode Live -NoRecognize -RadarStreamPath 'factory.io/Kaine/skywatch_simulated_radar'
```

Enter an authorized publishing password at the masked PowerShell prompt. The two existing destinations are `factory.io/Kaine/esp32_object_detechtion` and `factory.io/Kaine/skywatch_simulated_radar`. Use an authorized viewing session on [God eye, dashboard 13](https://iot.kh-drdc.com/?dashboardId=13) to check playback. Add `-RunSeconds 30` for a bounded session. The optional `-ValidateLive` run requires 600 continuous seconds of advancing frames before exercising owned-child recovery.

Passwords are supplied at runtime. FFmpeg receives the authenticated RTSP URL via process arguments, which privileged local process inspection can expose. Use the project logs and telemetry for diagnostics. [Validation and troubleshooting](VALIDATION.md) · [Factory-AIoT network evidence](FACTORY-AIOT-NETWORK-REPORT.md)

### Research and bench workflows

| Task | Entry point |
| --- | --- |
| Run offline regression tests | `.\.venv\Scripts\python.exe -B -m unittest discover` |
| Evaluate or retrain the detector | [Training workflow](training/README.md) |
| Evaluate and launch the workshop | `.\run-all.ps1`. For a streaming-only session with inference disabled, use `start.ps1 -NoRecognize` as shown above. |
| Classify local photos | Run `.\setup-photo.ps1`, then `.\.venv\Scripts\python.exe -B drone_photo.py <image-or-directory>`. Scores are relative and uncalibrated. |
| Enable the optional MQTT bench view | Add `-ConnectMqtt` and use the masked prompt. Follow the [bench guide](firmware/README.md). |

## Repository layout

```text
SkyWatch-AI/
├── start.ps1 / launch_runtime.py   Launcher and process supervision
├── camera.py / recognize.py       Capture and streaming runtime
├── vision.py / drone_photo.py     Vision pipeline and offline photo tool
├── dashboard.py / web/             Loopback API and browser interface
├── radar_stream.py                 Independent simulated radar publisher
├── training/                      Dataset, evaluation, and export tooling
├── firmware/                      ESP32 firmware and bench documentation
├── docs/screenshots/              Watermarked interface captures
├── docs/reports/                  Dated engineering reports
├── models/ / runtime/             Local model artifacts and run evidence
├── test_skywatch.py                Offline regression suite
├── test_annotated_rtsp.py          Loopback RTSP check
└── VALIDATION.md                  Methods, results, and troubleshooting history
```

## Roadmap

- Correlate webcam queue drops with encoder, tunnel, and ingest telemetry. Repeat the endurance test with hosted decoder statistics.
- Distinguish connection status from advancing video frames in stream health reporting.
- Evaluate recognition with flight-separated data and collect live latency, throughput, and false-alarm measurements.

## Author, credits, and licensing

**Rothanak SRENG (NAK-Kiet)**

Ingenuity footage and replay frames are credited to **NASA/JPL-Caltech/ASU/MSSS**. The detector and photo workflows build on the linked upstream models and datasets. [Ingenuity footage](https://science.nasa.gov/resource/mastcam-z-video-of-ingenuity-taking-off-and-landing/) · [NASA media guidelines](https://www.nasa.gov/nasa-brand-center/images-and-media/) · [Detector model](https://huggingface.co/pnt2110/anti_done) · [CLIP model card](https://huggingface.co/openai/clip-vit-base-patch32)

The repository has no top-level license file. The merged training data includes a CC BY-NC 4.0 source. Review its attribution and non-commercial terms before redistributing the dataset or derived model artifacts, and check applicable media terms for replay footage and captures. [Dataset license notes](training/README.md#dataset-license)
