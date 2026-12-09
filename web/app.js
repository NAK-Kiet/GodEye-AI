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
    publishing: ["ONLINE", "success"], connecting: ["CONNECTING", "warning"],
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
    ? `${vision.fps.toFixed(1)} FPS` : "—";
  byId("resolution").textContent = vision.resolution || "—";
  byId("recognition-results").hidden = vision.recognition_enabled !== true;
  const drone = vision.drone;
  const drones = Array.isArray(vision.drones) ? vision.drones : [];
  byId("objects").textContent = !previewActive ? "—"
    : drones.length > 1
      ? `${drones.length} DRONES · ${drones.filter((item) => item.locked).length} LOCKED`
      : drone?.visible && Number.isFinite(drone.confidence)
        ? `DRONE${drone.id ? ` #${padId(drone.id)}` : ""} ${Math.round(drone.confidence * 100)}% · ${drone.locked ? "LOCKED" : "VERIFYING"}${drone.tracking ? " · TRACKING" : ""}`
        : "NONE DETECTED";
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
    identity.textContent = `DRONE #${padId(item.id)}`;
    if (item.snapshot) {
      identity.setAttribute("aria-label", `Open recognition snapshot for drone #${padId(item.id)}`);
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
      Number.isFinite(item.range_m) ? `Est. range ${item.range_m.toFixed(0)} m` : "",
      Number.isFinite(item.bearing_deg) ? `Est. bearing ${item.bearing_deg.toFixed(0)}°` : "",
    ].filter(Boolean).join(" · ");
    row.append(time, identity, confidence);
    if (detail.textContent) row.append(detail);
    return row;
  }));
  byId("detections-empty").hidden = recognitionEvents.length > 0;

  const stream = vision.publish_error ? ["ERROR", "error"] : {
    publishing: ["ONLINE", "success"], connecting: ["CONNECTING", "warning"],
    "local recognition": ["LOCAL MODE", "cyan"], stopped: ["OFFLINE", "neutral"],
    stale: ["STALE", "warning"], idle: ["AWAITING", "neutral"],
  }[vision.status] || ["UNKNOWN", "neutral"];
  byId("stream").textContent = vision.publish_error || stream[0];
  setTone(byId("stream"), vision.publish_error ? "error" : stream[1]);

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
  byId("distance").textContent = Number.isFinite(sensor?.distance_cm) ? `${sensor.distance_cm.toFixed(1)} cm` : "—";
  byId("sensor").textContent = sensor ? sensor.sensor_status.replaceAll("_", " ") : "Awaiting physical sensor";
  byId("relay").textContent = status.relay?.toUpperCase() || "—";
  for (const button of relayButtons) {
    button.disabled = posting || !status.relay_ready || (status.pending && button.dataset.state === "on");
  }
  const result = status.last_command;
  byId("command").textContent = commandError || (status.pending ? "Awaiting ESP32 acknowledgement" :
    result?.result === "applied" ? `Confirmed by ESP32 · ${result.latency_ms} ms` :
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
    byId("distance").textContent = "—";
    byId("distance-panel").hidden = true;
    byId("sensor").textContent = "Sensor data unavailable";
    byId("relay").textContent = "—";
    byId("fps").textContent = "—";
    byId("resolution").textContent = "—";
    byId("objects").textContent = "—";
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
    const next = URL.createObjectURL(await response.blob());
    preview.src = next;
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    previewUrl = next;
    preview.hidden = false;
    previewState.hidden = true;
  } catch {
    preview.hidden = true;
    previewState.hidden = false;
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
  if (!replayFrame.hidden) setReplayStatus("Buffering replay…");
});
replay.addEventListener("stalled", () => {
  setReplayStatus(replayFrame.hidden ? "Loading replay…" : "Buffering replay…");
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
