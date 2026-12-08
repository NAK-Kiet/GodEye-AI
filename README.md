# GODEYE AI

**AI Vision Research Platform**

GODEYE AI is a drone workshop with an Integrated Webcam feed, live drone-only recognition, a prerecorded Ingenuity flight replay, and an independent simulated radar.

## Workshop startup

From the GODEYE AI workspace (`SkyWatch-AI`), close the previous launcher with Ctrl+C, then start both Factory-AIoT feeds with one command. Enter the RTSP password at the masked PowerShell prompt.

```powershell
.\start.ps1 -Mode Live -RadarStreamPath 'factory.io/Kaine/skywatch_simulated_radar'
```

Play **Ingenuity flight replay** on the local dashboard. Its illustrative box is hand-placed against the prerecorded timeline and carries no confidence score. The separate 720p camera feed has a **LIVE VIDEO FEED** HUD and a one-class YOLO drone detector. The **SIMULATED RADAR** sweep, rings, and blips operate independently of the camera, broker, and ESP32. [Local dashboard](http://127.0.0.1:8765/). [NASA/JPL-Caltech/ASU/MSSS footage](https://science.nasa.gov/resource/mastcam-z-video-of-ingenuity-taking-off-and-landing/)

AI vision is on by default. Use `-Mode Local` without the radar path to rehearse locally, or add `-NoRecognize` to show the HUD without inference. Use `-NoBrowser` to skip opening a browser or `-RunSeconds 15` for a bounded session.

### Interface and recognition labels

The dashboard and camera HUD share the GODEYE AI palette: deep navy panels, cyan accents, and green/amber/red status colors. The dashboard header shows **CAM-01**, the AI Vision state, uptime, and the UTC clock; the camera card shows camera status, measured FPS, resolution, and stream state. Recognition labels use compact monospaced text with the existing track ID and the genuine model confidence, for example **DRONE #01  LOCKED  87%**. Unconfirmed model hits are labeled **VERIFYING** instead, so an uncertain result is visibly distinct from a confirmed tracker lock. The simulated radar and the prerecorded Ingenuity replay are both marked **SIMULATION**; the replay's `DRONE #01 | LOCKED | SIMULATION` badge is illustrative only and is separated from live camera recognition.

### Visual verification

A headless Chrome pass checked the dashboard at 1440, 980, 900, and 430 px widths: no horizontal overflow, no clipped header fields, and no header overlap. The header status strip, camera stats, recognition history, `SIMULATION` badges, and the replay's green `DRONE #01 | LOCKED | SIMULATION` badge were present at every width; the preview was a complete 1280×720 image. The standalone radar page animated, held still when paused, and redrew on a range change, and the pass captured zero console errors. Screenshots: [desktop dashboard](docs/screenshots/dashboard-desktop.png) · [mobile dashboard](docs/screenshots/dashboard-mobile.png) · [simulated radar](docs/screenshots/radar-simulated.png) · [HUD render check](docs/screenshots/hud-render-check.png). The HUD render check is a synthetic 1280×720 frame, not a camera capture; the latest automated run also produced `runtime/ui-check/` captures and a synthetic HUD set covering all four states under `runtime/hud-render/`.

To run the offline checks and the live workshop in one command, use `run-all.ps1`. It runs the unit tests, evaluates the selected model on the 2,166-image held-out drone test split (results land in `training/runs/eval-*.json`), then starts the localhost dashboard and Factory-AIoT in Live mode. Evaluation runs first so the live detector has the free GPU.

```powershell
.\run-all.ps1
```

Pass `-Model <path>`, `-Batch`, or `-Device` to tune the evaluation; `-SkipEval` or `-SkipTests` to skip steps; `-Mode Local` to rehearse without Factory-AIoT; and `-RunSeconds 30` for a bounded session.

### Keeping the detector drone-only

The live detector is a single `drone` class trained with public **non-drone** images as empty-label negatives: COCO 2017 val frames (people, faces, heads, animals, and everyday scenes) plus empty room frames. That teaches the model to stay silent on everything that is not a drone, which is what stops faces and background objects from being boxed. To rebuild the training set and retrain, see [`training/README.md`](training/README.md) and `training/retrain_full.ps1`; the exported 480/640 ONNX files land in `models/` and the launcher picks them up automatically. If a false box still appears, raise `SKYWATCH_STATIC_CONFIDENCE` (default `0.60`) or `SKYWATCH_START_CONFIDENCE` (default `0.20`) before launch.

### Measured recognition accuracy

An offline report (`training/recognition_report.py`, 640 ONNX with letterbox and plain NMS at IoU 0.70) scored the model on a leakage-audited **1,553-image subset** of the 2,166 held-out drone test images. The full split is frame-heavy: **28.3%** of its images have a near-duplicate in train/val at 64-bit dHash ≤ 6 (**96%** at ≤ 16), so 613 near-duplicates were excluded. This measures the exported detector, not the live tracker. At a 0.25 confidence gate it measured **precision 0.918, recall 0.932, F1 0.925**, mean IoU **0.822**, and **0.023 duplicate boxes per image**. Lowering the gate to 0.10 raised recall to **0.945** but cut precision to **0.831**; raising it to 0.50 reached **0.967** precision at **0.889** recall. On **2,216 leakage-free non-drone controls** the detector fired on **3.8%** of images at 0.25 (COCO general 1.7%; cropped airplane 23.3%, bird 12.1%, frisbee 13.9%, kite 14.9%) and on **6.1%** through the live fusion/ROI pipeline at its shipped 0.12 gate. The 414 model-mined hard negatives are reported separately (**26.3%** at 0.25) and are selection-biased, not a clean control. Confusion is reduced but not eliminated, and 100% accuracy is not achievable with this model. Full tables, the leakage audit, and method limits are in [VALIDATION.md](VALIDATION.md).

A separate 30-minute `-NoRecognize` local run held **mean 23.95 FPS** (minimum 22.68), **0.22 CPU cores**, **297 MB mean RSS**, 2 dropped input frames, 0 retries/reconnects, and 0 process restarts over 1,800 s, then released its port and child processes cleanly.

### Live drone recognition and tracking

```powershell
.\start.ps1 -Mode Live -RadarStreamPath 'factory.io/Kaine/skywatch_simulated_radar'
```

The one-class `drone` YOLO11n model draws a green rectangle and a compact label such as **DRONE #01  LOCKED  87%** into the same webcam frames sent to the local preview and Factory-AIoT widget 82. Unconfirmed model hits are labeled **VERIFYING** until the tracker reaches its lock state, so an uncertain result is never presented as a confirmed identification. YOLO runs on a separate worker at about 10 Hz, while optical flow follows the box between detections. A background-subtraction motion detector runs on every frame as an internal fallback so a moving drone stays associated while the model briefly misses it. Motion alone never draws or publishes a box: nothing appears on the HUD until YOLO confirms a drone. A model confirmation starts the track and immediately sets the **locked** targeting state, then the tracker keeps following the drone with optical flow and re-acquires it after gaps instead of dropping the box. The lock clears when the drone leaves the frame, after `SKYWATCH_LOCK_FLOW_MAX_AGE` (default `2.5` seconds) without a new model or motion detection even if optical flow still follows the box, or after `SKYWATCH_LOCK_MAX_AGE` (default `30` seconds) without any tracking update. The model's single class means ordinary chairs, cups, and keyboards are not labeled; static furniture is rejected unless the model is confident. Partial detections that overlap are merged into one full-drone box, and the tracker smooths the box and keeps predicting it through short detection gaps. Set `SKYWATCH_BOX_GROW` (default `1.30`) before launching to widen the reported box if the detector still under-boxes the airframe. A detection must repeat across `SKYWATCH_CONFIRM_HITS` (default `2`) ticks before a track starts. Moving candidates need `SKYWATCH_START_CONFIDENCE` (default `0.20`) and static candidates need `SKYWATCH_STATIC_CONFIDENCE` (default `0.60`). A model detection below the static threshold must also show motion on consecutive model ticks, and the tracker ignores motion for its first `SKYWATCH_TRACK_WARMUP_FRAMES` (default `8`) frames so camera auto-exposure at startup cannot seed a static false lock. YOLO reports down to `SKYWATCH_DETECTION_FLOOR` (default `0.08`) and keeps boxes at `SKYWATCH_DETECTION_THRESHOLD` (default `0.12`). The motion gate is tuned with `SKYWATCH_MOTION_MIN` (default `0.0015`) and `SKYWATCH_MOTION_DIFF` (default `18`); the motion fallback uses `SKYWATCH_MOTION_DETECTOR` (`1`), `SKYWATCH_MOTION_CONFIDENCE` (default `0.34`), `SKYWATCH_MOTION_AREA_MIN`/`MAX`, and `SKYWATCH_MOTION_VAR`. Tracking memory is set by `SKYWATCH_CANDIDATE_MAX_AGE`, `SKYWATCH_TRACK_MAX_AGE` (default `1.50`), `SKYWATCH_CANDIDATE_REACH`, and `SKYWATCH_ASSOCIATION_REACH`. Lock behaviour is tuned with `SKYWATCH_LOCK_MAX_AGE` (default `30`), `SKYWATCH_LOCK_REACQUIRE_AFTER` (default `0.75`), and `SKYWATCH_LOCK_CONFIDENCE` (default `0.20`). A locked box cannot shrink below `SKYWATCH_LOCK_SIZE_RATIO` (default `0.30`) or grow past `SKYWATCH_LOCK_SIZE_MAX_RATIO` (default `3.0`) of its confirmed size, never drops below `SKYWATCH_MIN_TRACK_PIXELS` (default `12`), and re-acquires only within `SKYWATCH_LOCK_REACQUIRE_REACH` (default `3.0`) box lengths so it cannot jump across the frame. Motion-only candidates need `SKYWATCH_MOTION_CONFIRM_HITS` (default `3`) consecutive moving ticks before a track starts. For small or distant drones, motion-gated zoom (`SKYWATCH_ROI_ZOOM`, default `1`) runs the model again on a magnified crop around each moving blob, and optional sliced inference (`SKYWATCH_TILES`, default `0`; set `2` for a 2×2 grid) raises recall further at proportional GPU cost. Zoom crops only count above `SKYWATCH_ROI_CONFIDENCE` (default `0.40`) and motion tracks are never rendered, so moving background objects are not boxed. Optional horizontal-flip test-time augmentation (`SKYWATCH_TTA=1`) fuses a mirrored inference pass and recovers a few more drones at roughly double inference cost. Raw frames and detection events are written to `runtime/diag/` for accuracy review. Raise the confidence values if other objects are still labeled; lower them if the drone is missed.

### Offline drone-photo recognition

Install the separate CPU photo dependencies and hash-checked CLIP assets once, then pass local photo files or a folder. Only setup needs Internet access.

```powershell
.\setup-photo.ps1
.\.venv\Scripts\python.exe -B drone_photo.py 'C:\path\to\photos' --json runtime/drone-photo-results.json
```

The tool classifies the whole photo and ranks FPV drone, camera drone, airplane or helicopter, and other object or scene. It reports relative scores among those descriptions, including a combined score for the two drone descriptions. These scores are uncalibrated and the tool can confuse drone subtypes. [CLIP model card](https://huggingface.co/openai/clip-vit-base-patch32) · [Quantized ONNX model](https://huggingface.co/Xenova/clip-vit-base-patch32/blob/main/onnx/model_quantized.onnx)

The launcher owns its child processes and releases its camera and ports when stopped with Ctrl+C. It checks the existing Python environment, DirectShow, and the live streaming binaries. Startup diagnostics go to `runtime/dashboard.log`, `runtime/recognize.log`, and `runtime/radar_stream.log`. Radar progress goes to `runtime/radar-stream.json`.

The workshop runs the webcam at 1280×720 and 24 FPS, with the independent radar at 15 FPS. Camera capture, encoder writes, preview JPEG generation, drone inference and tracking, and publisher recovery run independently. Capture and encoder handoffs keep the newest pending frame. The camera HUD stays visible with recognition enabled, and a mild gamma lift brightens midtones.

Add `-ValidateLive` to the workshop command to measure 600 continuous seconds of advancing frames on both publishers. The window resets when either stream leaves the publishing state or the process pair changes. The check then stops its own webcam encoder and tunnel one at a time to test recovery. The report is `runtime/live-validation.json`. For signed-in playback, compare both video receivers in Chrome's WebRTC Internals. Factory-AIoT can display a lower adaptive resolution than the published source.

### Setup and optional bench mode

On a fresh workspace use Python 3.12, FFmpeg with DirectShow and libx264, and cloudflared. Run `setup.ps1` under the existing PowerShell policy to prepare the virtual environment and verify the drone model.

Use `-ConnectMqtt` for the separate physical bench, with the MQTT password in its masked prompt. This opens the bench view at `/?bench=1`. GPIO 27 is reserved and relay arming remains disabled. [ESP32 bench guide](firmware/README.md)

Run `recognize.py --benchmark <path> --frames 60` for controlled footage or a drone fixture. The original standalone camera service remains in `camera.py`. Stop the workshop launcher before using it, since both need exclusive webcam access.

## Architecture

```mermaid
flowchart LR
    Cam[Integrated Webcam] --> Capture[FFmpeg DirectShow capture]
    Capture --> Vision[Webcam HUD, drone YOLO and tracker]
    Vision --> Preview[Local preview and health]
    Preview --> Dashboard[Local GODEYE AI dashboard]
    Vision --> Encoder[FFmpeg H.264 encoder]
    Encoder --> Tunnel[cloudflared on loopback 18554]
    Tunnel --> RTSP[Factory-AIoT RTSP]
    RTSP --> Playback[WebRTC player and widget 82]
    Sensor[Ultrasonic sensor] --> ESP[ESP32]
    ESP --> Broker[Factory-AIoT MQTT over WSS]
    Broker --> ESP
    Broker <--> Dashboard
    ESP --> Relay[Relay and low-voltage indicator]
    Simulation[Simulated radar] --> Dashboard
    Simulation --> RadarEncoder[Independent radar encoder]
    RadarEncoder --> RadarTunnel[cloudflared on loopback 18555]
    RadarTunnel --> RadarWidget[SIMULATED RADAR Live Camera]
```

One FFmpeg capture process opens the exact DirectShow device `Integrated Webcam` at 720p/30 FPS and paces delivered frames to the 24 FPS workshop profile. Capture and the network encoder use latest-frame handoff. The HUD separates the source, measured FPS and RTSP state, and UTC clock into three groups on a high-contrast strip. The 1280x720 local JPEG refreshes up to eight times a second. Clean shutdown removes the preview, and the HTTP service rejects previews older than three seconds.

The local browser never receives MQTT or RTSP credentials. FFmpeg receives its authenticated RTSP URL through its process arguments, so a process inspector with sufficient local privileges can access it during publishing. FFmpeg diagnostics redact the RTSP URL before display. The dashboard binds exclusively to loopback and accepts relay writes only from the local dashboard origin. The physical relay receives exclusively manual commands.

## Factory-AIoT configuration

| Function | Configured value |
| --- | --- |
| Dashboard | [God eye, ID 13](https://iot.kh-drdc.com/?dashboardId=13) |
| Live Camera | Widget 82, `Detechtion` |
| Simulated radar Live Camera | `factory.io/Kaine/skywatch_simulated_radar` |
| Broker and username | `wss://iot-mqtt-broker.kh-drdc.com/`, `Kaine` |
| RTSP host | `iot-rtsp.kh-drdc.com` |
| Stream path | `factory.io/Kaine/esp32_object_detechtion` |
| Playback | [Direct WebRTC player](https://iot-webrtc.kh-drdc.com/factory.io/Kaine/esp32_object_detechtion) |
| Local tunnel | `127.0.0.1:18554` |

Live mode starts the local preview as soon as it receives webcam frames. The launcher reports Factory-AIoT RTSP status separately. If the server rejects the publisher, restart with the publishing credentials from widget 82's Connect tab. Use an account authorized to view the stream to verify the live HUD in widget 82. [Factory-AIoT widget guide](https://iot.kh-drdc.com/help)

The simulated radar is available on the local dashboard and at the standalone radar page. The Factory-AIoT **SIMULATED RADAR** Live Camera uses its own H.264 feed at 640x480 and 15 FPS, with a separate tunnel on loopback port 18555. The video renderer follows a monotonic frame clock and skips missed slots after a stall. [Standalone radar](http://127.0.0.1:8765/radar)


The older Factory-AIoT Textbox, widget 83, remains assigned to God eye. Its topic and device configuration are preserved. The workshop launcher needs only RTSP, and the separate radar publisher never uses the ESP32 topic.

## MQTT contract

All GODEYE AI messages are UTF-8 JSON with QoS 0 and no retain flag. The dashboard considers readings and the device offline after eight seconds without fresh messages. The firmware reports sensor and device status about every two seconds while connected. `timestamp_ms` is Unix time in UTC milliseconds or `null` before clock synchronization.

| Topic | Direction and fields |
| --- | --- |
| `factory.io/Kaine/esp32_ultrasonic` | ESP32 → dashboard. `distance_cm`, `timestamp_ms`, `sensor_status` (`ok`, `no_echo`, `out_of_range`), `connectivity_status`. Distance is `null` on measurement failure. |
| `factory.io/Kaine/skywatch/device/status` | ESP32 → dashboard. `boot_id` changes with each MQTT session. Also sends `connectivity_status`, `relay_ready`, `timestamp_ms`. |
| `factory.io/Kaine/skywatch/relay/set` | Dashboard → ESP32. `state` (`on` or `off`), `request_id`, `boot_id`, `issued_at_ms`. The session and short timestamp window constrain stale ON commands. |
| `factory.io/Kaine/skywatch/relay/state` | ESP32 → dashboard. `state`, `boot_id`, `request_id` for an acknowledgement or an empty string for periodic state feedback. The state reflects the GPIO command. |

The three `skywatch` topics are project additions and need broker ACL confirmation. Sensor measurements remain independent of the animated simulation. Relay feedback confirms the commanded GPIO state. The bench test must verify physical contacts and indicator behavior separately.

## Hardware, evidence, and workshop script

- [Bench wiring and provisioning](firmware/README.md)
- [Test evidence and outstanding checks](VALIDATION.md)

1. Start the local dashboard and one camera service. Show the Integrated Webcam and fly the physical FPV drone in view. Confirm that the green **DRONE** box follows the drone, shows its model confidence, and clears after the drone leaves. Read the timestamp and actual frame rate.
2. Sign in to the direct WebRTC player and the God eye dashboard. Compare the visible feed with the local timestamp, then verify widget 82. Use the running soak report for the ten-minute streaming test.
3. After the ESP32 is provisioned, place a flat target at two measured distances. Compare the displayed centimeters and disconnect the sensor to demonstrate the failure status. Reconnect Wi-Fi and observe recovery.
4. Pause the simulated sweep, change its range, and point out the **SIMULATED** label. The ultrasonic measurement stays in its own panel.
5. With the low-voltage indicator connected to verified relay contacts, click **On** and **Off**. Verify both the physical indicator and the ESP32 acknowledgement. Test the automatic timeout and communication-loss behavior separately from the recognition demonstration.
6. Stop the publisher with Ctrl+C. Verify that the preview and stream stop, confirm port `18554` is free, and launch the publisher again.

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Python or FFmpeg unavailable in a managed shell | Verify the installed executables and use the session’s per-command approval where required. |
| Port 8765 or 18554 occupied | Identify the owning process and stop your own service through its terminal. A free alternate dashboard port can be selected with `-Port`. |
| Integrated Webcam cannot open | Close any other webcam owner. Use FFmpeg’s DirectShow device listing to check the exact device name. |
| Startup reports a missing drone model | Run `.\setup.ps1` to download and hash-check `models/drone-yolo11n-480.onnx`, or pass `-Model <path>` to `start.ps1`. |
| WebRTC returns 401 | Authenticate in the player using approved playback credentials and separately confirm that dashboard 13 can display widget 82. |
| MQTT offline | Verify the MQTT credential, WSS path `/`, TLS trust and the broker’s MQTT topic ACLs. |
| Dashboard shows stale sensor data | Check ESP32 power, Wi-Fi, MQTT subscription, device clock and the exact sensor topic. |
| Relay controls disabled | Verify that the device is online, the relay is armed in firmware, clock sync has completed and both sides can access their relay topics. |
| Preview works while stream shows Connecting | Local capture is active. Check the RTSP password, cloudflared and publisher events for Factory-AIoT connectivity. |

The launcher prefers `models/drone-yolo11n-finetuned-640.onnx`, then `models/drone-yolo11n-finetuned-480.onnx`, and otherwise falls back to the setup-downloaded `models/drone-yolo11n-480.onnx` from [pnt2110/anti_done](https://huggingface.co/pnt2110/anti_done). Override the choice with `.\start.ps1 -Model <path>`. The fine-tuned file is produced locally by the training toolkit and is not committed; the detector infers 480/640 input size from the filename. The model is one-class `drone`; review its mixed data-source license before redistribution. See [`training/README.md`](training/README.md) to download the merged dataset, evaluate a model on its test split, or fine-tune and export a new ONNX file. Firmware uses ESP-IDF’s [ESP-MQTT component](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32/api-reference/protocols/mqtt.html).
