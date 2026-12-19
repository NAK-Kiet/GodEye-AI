"use strict";

const byId = (id) => document.getElementById(id);
const showBench = new URLSearchParams(location.search).get("bench") === "1";
if (showBench) for (const element of document.querySelectorAll("[data-bench]")) element.hidden = false;
const relayButtons = document.querySelectorAll("button[data-state]");
const TONES = ["tone-neutral", "tone-success", "tone-warning", "tone-error", "tone-cyan"];
let posting = false;
let commandError = "";
let previewActive = false;

function setTone(node, tone) {
  node.classList.remove(...TONES);
  node.classList.add(`tone-${tone}`);
}

function connection(id, online) {
  const node = byId(id);
  if (!node) return;
  node.textContent = online ? "ONLINE" : "OFFLINE";
  node.dataset.online = String(online);
  setTone(node, online ? "success" : "neutral");
}

function padId(value) {
  return String(value ?? "").padStart(2, "0");
}

const historyTime = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium", timeStyle: "medium", timeZone: "UTC",
});

function updateClock() {
  const now = new Date();
  byId("utc-clock").textContent = now.toISOString().slice(11, 19);
  byId("utc-date").textContent = now.toISOString().slice(0, 10);
}

function render(status) {
  const seconds = status.uptime_seconds;
  byId("uptime").textContent = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((value) => String(value).padStart(2, "0")).join(":");
  const vision = status.vision;
  previewActive = ["publishing", "connecting", "publish failed", "local recognition"].includes(vision.status);
  const camera = {
    publishing: ["ONLINE", "success"], connecting: ["ONLINE", "success"],
    "publish failed": ["ONLINE", "success"], "local recognition": ["ONLINE", "success"],
    stopped: ["OFFLINE", "neutral"], stale: ["STALE", "warning"], idle: ["STANDBY", "neutral"],
  }[vision.status] || ["UNKNOWN", "neutral"];
  byId("vision").textContent = camera[0];
  setTone(byId("vision"), camera[1]);

  const recognition = !vision.recognition_enabled ? ["STANDBY", "neutral"]
    : vision.status === "stopped" ? ["OFFLINE", "neutral"]
    : vision.status === "stale" ? ["STALE", "warning"]
    : !previewActive ? ["STANDBY", "neutral"]
    : vision.inference_ms == null ? ["STARTING", "warning"] : ["ACTIVE", "success"];
  byId("recognition-status").textContent = recognition[0];
  setTone(byId("recognition-status"), recognition[1]);
  byId("preview-state").textContent = previewActive ? "Waiting for a camera frame" : "Camera preview unavailable";

  byId("fps").textContent = previewActive && Number.isFinite(vision.fps)
    ? `${vision.fps.toFixed(1)} FPS` : "â€”";
  byId("resolution").textContent = previewActive ? vision.resolution || "â€”" : "â€”";
  byId("recognition-results").hidden = vision.recognition_enabled !== true;
  const drone = vision.drone;
  const drones = Array.isArray(vision.drones) ? vision.drones : [];
  const threat = String(drone?.threat_level || (drones[0]?.threat_level) || "").toUpperCase();
  const threatScore = Number.isFinite(drone?.threat_score) ? drone.threat_score : (Number.isFinite(drones[0]?.threat_score) ? drones[0].threat_score : null);
  const threatTone = {CRITICAL:"error", HIGH:"error", MEDIUM:"warning", LOW:"cyan"}[threat] || "neutral";
  const isCoasting = Boolean(drone?.coasting);
  const isLocked = Boolean(drone?.locked) && !isCoasting;
  const banner = byId("threat-banner");
  if (banner) {
    banner.textContent = !previewActive ? "AIRSPACE STATUS UNAVAILABLE"
      : drones.length ? `AIRSPACE ALERT ${threat || "LOW"} \u00b7 ${drones.length} TRACK${drones.length===1?"":"S"}${threatScore!=null?` \u00b7 SCORE ${threatScore.toFixed(1)}`:""}${isCoasting?" \u00b7 COASTING":""}${drones.some(d=>d.approaching)?" \u00b7 APPROACHING":""}`
      : "AIRSPACE CLEAR \u00b7 No active drone track";
    setTone(banner, !previewActive ? "neutral" : (drones.length ? (isCoasting ? "warning" : threatTone) : "success"));
  }
  byId("objects").textContent = !previewActive ? "\u2014"
    : drones.length > 1
      ? `${drones.length} CANDIDATES \u00b7 ${drones.filter((item) => item.locked).length} LOCKED${drones.some((item)=>item.coasting) ? " \u00b7 COASTING" : ""} \u00b7 ${threat || "LOW"}`
      : drone?.visible && Number.isFinite(drone.confidence)
        ? `CANDIDATE${drone.id ? ` #${padId(drone.id)}` : ""} ${Math.round(drone.confidence * 100)}% \u00b7 ${isCoasting ? "COASTING (PREDICTED)" : (isLocked ? "LOCKED" : "VERIFYING")}${drone.tracking ? " \u00b7 TRACKING" : ""} \u00b7 ${threat || "LOW"}${drone.approaching ? " \u00b7 APPROACHING" : ""}`
        : "NONE DETECTED";

  // HUD overlay: locked = solid cyan, coasting = dashed amber predictive.
  const overlay = byId("target-overlay");
  const reticle = byId("target-reticle");
  const tag = byId("target-tag");
  if (overlay && reticle && tag) {
    const showReticle = previewActive && drone && (drone.visible || drone.coasting) && drone.crosshair_error;
    overlay.hidden = !showReticle;
    reticle.classList.toggle("locked", Boolean(isLocked));
    reticle.classList.toggle("coasting", Boolean(isCoasting));
    if (showReticle) {
      const err = drone.crosshair_error || {x:0,y:0};
      const x = ((Number(err.x) || 0) + 1) * 50;
      const y = ((Number(err.y) || 0) + 1) * 50;
      reticle.style.left = `${Math.min(95, Math.max(5, x))}%`;
      reticle.style.top = `${Math.min(95, Math.max(5, y))}%`;
      tag.textContent = isCoasting ? "COASTING" : (isLocked ? "LOCKED" : "VERIFYING");
    }
  }

  const fmt = (v, digits=2) => (Number.isFinite(v) ? Number(v).toFixed(digits) : "—");
  const ce = drone?.crosshair_error;
  byId("crosshair-error").textContent = (previewActive && ce && Number.isFinite(ce.x) && Number.isFinite(ce.y))
    ? `x ${fmt(ce.x, 3)} / y ${fmt(ce.y, 3)}` : "—";
  const ae = drone?.angular_error_deg;
  byId("angular-error").textContent = (previewActive && ae && Number.isFinite(ae.azimuth) && Number.isFinite(ae.elevation))
    ? `az ${fmt(ae.azimuth, 2)}° / el ${fmt(ae.elevation, 2)}°` : "—";
  const av = drone?.angular_velocity_deg_s;
  byId("angular-rate").textContent = (previewActive && av && Number.isFinite(av.azimuth) && Number.isFinite(av.elevation))
    ? `az ${fmt(av.azimuth, 1)}°/s / el ${fmt(av.elevation, 1)}°/s` : "—";
  const lat = vision.latency_ms || {};
  const total = lat.total_latency_ms;
  const stride = vision.detect_stride;
  byId("latency-ms").textContent = (previewActive && Number.isFinite(total))
    ? `${fmt(total, 1)} ms${Number.isFinite(stride) ? ` (stride ${stride})` : ""}` : "—";
  const history = Array.isArray(vision.detection_history) ? vision.detection_history : [];
  const recognitionEvents = history.filter((item) => item?.event === "lock").slice(-8).reverse();
  byId("detections").replaceChildren(...recognitionEvents.map((item) => {
    const row = document.createElement("li");
    const time = document.createElement("time");
    const recordedAt = new Date(item.at);
    if (item.at && Number.isFinite(recordedAt.getTime())) {
      time.dateTime = item.at;
      time.textContent = historyTime.format(recordedAt) + " UTC";
    } else {
      time.textContent = "Time unavailable";
    }
    const identity = document.createElement(item.snapshot ? "a" : "span");
    identity.className = "detection-id";
    identity.textContent = `CANDIDATE #${padId(item.id)}`;
    if (item.snapshot) {
      identity.setAttribute("aria-label", `Open recognition snapshot for candidate #${padId(item.id)}`);
      identity.href = `/detections/${encodeURIComponent(item.snapshot)}`;
      identity.target = "_blank";
      identity.rel = "noopener";
    }
    const confidence = document.createElement("span");
    confidence.className = "detection-confidence";
    confidence.textContent = Number.isFinite(item.confidence) ? `${Math.round(item.confidence * 100)}% confidence` : "Confidence unavailable";
    const detail = document.createElement("span");
    detail.className = "detection-detail";
        detail.textContent = [
      item.threat_level ? `Threat ${String(item.threat_level).toUpperCase()}` : "",
      Number.isFinite(item.range_m) ? `Est. range ${item.range_m.toFixed(0)} m` : "",
      Number.isFinite(item.bearing_deg) ? `Est. bearing ${item.bearing_deg.toFixed(0)} deg` : "",
      item.approaching ? "Approaching" : "",
    ].filter(Boolean).join(" \u00b7 ");
    row.append(time, identity, confidence);
    if (detail.textContent) row.append(detail);
    return row;
  }));
  byId("detections-empty").hidden = recognitionEvents.length > 0;

  const stream = {
    publishing: ["ONLINE", "success"],
    connecting: [vision.rtsp_reconnects > 0 ? "RECONNECTING" : "CONNECTING", "warning"],
    "publish failed": [vision.publish_error || "PUBLISH FAILED", "error"],
    "local recognition": ["LOCAL MODE", "cyan"], stopped: ["OFFLINE", "neutral"],
    stale: ["STALE", "warning"], idle: ["AWAITING", "neutral"],
  }[vision.status] || ["UNKNOWN", "neutral"];
  byId("stream").textContent = stream[0];
  setTone(byId("stream"), stream[1]);

  if (showBench) renderBench(status);
  const events = showBench ? status.events : status.events.filter((event) => event.message.startsWith("Recognition "));
  byId("events").replaceChildren(...events.map((event) => {
    const row = document.createElement("li");
    const time = document.createElement("time");
    time.dateTime = event.timestamp;
    time.textContent = new Date(event.timestamp).toLocaleTimeString();
    row.append(time, showBench ? event.message : event.message.replace(/^Recognition (?!event )/, "AI Vision "));
    return row;
  }));
  byId("events-empty").hidden = events.length > 0;
}

function renderBench(status) {
  connection("mqtt", status.mqtt);
  connection("esp32", status.esp32);
  const sensor = status.sensor;
  byId("distance-panel").hidden = sensor?.sensor_status !== "ok" || !Number.isFinite(sensor?.distance_cm);
  byId("distance").textContent = Number.isFinite(sensor?.distance_cm) ? `${sensor.distance_cm.toFixed(1)} cm` : "â€”";
  byId("sensor").textContent = sensor ? sensor.sensor_status.replaceAll("_", " ") : "Awaiting physical sensor";
  byId("relay").textContent = status.relay?.toUpperCase() || "â€”";
  for (const button of relayButtons) {
    button.disabled = posting || !status.relay_ready || (status.pending && button.dataset.state === "on");
  }
  const result = status.last_command;
  byId("command").textContent = commandError || (status.pending ? "Awaiting ESP32 acknowledgement" :
    result?.result === "applied" ? `Confirmed by ESP32 Â· ${result.latency_ms} ms` :
    result ? result.result : status.relay_ready ? "Manual low-voltage indicator control" :
    "Manual relay control unavailable");
}

async function update() {
  try {
    const response = await fetch("/api/status", {signal: AbortSignal.timeout(2500)});
    if (!response.ok) throw new Error("Dashboard unavailable");
    render(await response.json());
  } catch {
    previewActive = false;
    byId("preview-state").textContent = "Dashboard server unreachable";
    connection("mqtt", false);
    connection("esp32", false);
    for (const button of relayButtons) button.disabled = true;
    byId("distance").textContent = "â€”";
    byId("distance-panel").hidden = true;
    byId("sensor").textContent = "Sensor data unavailable";
    byId("relay").textContent = "â€”";
    byId("fps").textContent = "â€”";
    byId("resolution").textContent = "â€”";
    byId("objects").textContent = "â€”";
    byId("vision").textContent = "UNAVAILABLE";
    setTone(byId("vision"), "error");
    byId("recognition-status").textContent = "OFFLINE";
    setTone(byId("recognition-status"), "error");
    byId("stream").textContent = "DASHBOARD OFFLINE";
    setTone(byId("stream"), "error");
    byId("command").textContent = "Dashboard server unreachable";
  }
}

for (const button of relayButtons) {
  button.addEventListener("click", async () => {
    posting = true;
    commandError = "";
    for (const control of relayButtons) control.disabled = true;
    try {
      const response = await fetch("/api/relay", {
        method: "POST",
        headers: {"Content-Type": "application/json", "X-SkyWatch-Action": "relay"},
        body: JSON.stringify({state: button.dataset.state}),
        signal: AbortSignal.timeout(3000),
      });
      if (!response.ok) commandError = (await response.json()).message || "Relay command failed";
    } catch {
      commandError = "Unable to reach dashboard server";
    } finally {
      posting = false;
      await update();
    }
  });
}

async function poll() {
  await update();
  setTimeout(poll, 1000);
}
updateClock();
setInterval(updateClock, 1000);
poll();

const preview = byId("preview");
const previewState = byId("preview-state");
let previewUrl = null;
async function refreshPreview() {
  try {
    if (!previewActive) throw new Error("Preview inactive");
    const response = await fetch("/api/preview", {signal: AbortSignal.timeout(1000)});
    if (!response.ok || response.status === 204) throw new Error("Preview unavailable");
    const frame = await response.blob();
    if (!previewActive) throw new Error("Preview inactive");
    const next = URL.createObjectURL(frame);
    preview.src = next;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = next;
    preview.hidden = false;
    previewState.hidden = true;
  } catch {
    preview.hidden = true;
    previewState.hidden = false;
    preview.removeAttribute("src");
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = null;
  } finally {
    setTimeout(refreshPreview, 125);
  }
}
refreshPreview();

const replay = byId("flight-replay");
const flightBox = byId("flight-box");
const replayFrame = byId("replay-frame");
const replayState = byId("replay-state");

function setReplayStatus(message) {
  replayState.textContent = message;
  replayState.hidden = !message;
}

let replayLoadTimer = setTimeout(() => {
  if (replayFrame.hidden && !replay.error) {
    setReplayStatus("Replay is taking longer than expected. Check that the media file is available.");
  }
}, 12000);

function showReplay() {
  clearTimeout(replayLoadTimer);
  replayFrame.hidden = false;
  setReplayStatus("");
  placeFlightBox(replay.currentTime);
}

replay.addEventListener("playing", showReplay);
replay.addEventListener("canplay", showReplay);
replay.addEventListener("loadeddata", showReplay);
replay.addEventListener("waiting", () => {
  if (!replayFrame.hidden) setReplayStatus("Buffering replayâ€¦");
});
replay.addEventListener("stalled", () => {
  setReplayStatus(replayFrame.hidden ? "Loading replayâ€¦" : "Buffering replayâ€¦");
});
function showReplayError() {
  clearTimeout(replayLoadTimer);
  replayFrame.hidden = true;
  flightBox.hidden = true;
  setReplayStatus("Replay unavailable. The media file could not be loaded.");
}
replay.addEventListener("error", showReplayError);
// Hand-placed vertical positions in percent of the prerecorded frame.
const visiblePasses = [
  [[0, 70], [1.15, 70], [2, 52], [3, 9], [3.25, 0]],
  [[6.65, 0], [7, 12], [8, 60], [9, 71], [10, 71]],
];
function placeFlightBox(seconds) {
  if (replay.seeking) {
    flightBox.hidden = true;
    return;
  }
  const pass = visiblePasses.find((points) => seconds >= points[0][0] && seconds <= points.at(-1)[0]);
  flightBox.hidden = !pass || replayFrame.hidden;
  if (!pass) return;
  const next = pass.findIndex(([time], index) => index > 0 && seconds <= time);
  const [start, top] = pass[next - 1];
  const [end, nextTop] = pass[next];
  flightBox.style.top = `${top + (nextTop - top) * (seconds - start) / (end - start)}%`;
}
for (const event of ["seeking", "seeked", "timeupdate"]) {
  replay.addEventListener(event, () => placeFlightBox(replay.currentTime));
}
if (replay.requestVideoFrameCallback) {
  const placeOnFrame = (_, frame) => {
    if (!replay.paused) placeFlightBox(frame.mediaTime);
    replay.requestVideoFrameCallback(placeOnFrame);
  };
  replay.requestVideoFrameCallback(placeOnFrame);
}
if (replay.error) showReplayError();
else if (replay.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA) showReplay();
