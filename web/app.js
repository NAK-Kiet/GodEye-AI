"use strict";

const byId = (id) => document.getElementById(id);
const showBench = new URLSearchParams(location.search).get("bench") === "1";
if (showBench) for (const element of document.querySelectorAll("[data-bench]")) element.hidden = false;
const relayButtons = document.querySelectorAll("button[data-state]");
let posting = false;
let commandError = "";
let previewActive = false;

function connection(id, online) {
  const node = byId(id);
  node.textContent = online ? "Online" : "Offline";
  node.dataset.online = String(online);
}

function render(status) {
  const seconds = status.uptime_seconds;
  byId("uptime").textContent = [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((value) => String(value).padStart(2, "0")).join(":");
  const vision = status.vision;
  previewActive = ["publishing", "connecting", "publish failed", "local recognition"].includes(vision.status);
  byId("vision").textContent = {
    publishing: "Active", connecting: "Active", "publish failed": "Active", "local recognition": "Active",
    stopped: "Stopped", stale: "Telemetry stale", idle: "Idle",
  }[vision.status] || "Unknown";
  byId("fps").textContent = previewActive && Number.isFinite(vision.fps)
    ? `${vision.fps.toFixed(1)} FPS` : "—";
  byId("recognition-results").hidden = vision.recognition_enabled !== true;
  const drone = vision.drone;
  const drones = Array.isArray(vision.drones) ? vision.drones : [];
  byId("objects").textContent = !previewActive ? "—"
    : drones.length > 1
      ? `${drones.length} DRONES · ${drones.filter((item) => item.locked).length} locked`
      : drone?.visible && Number.isFinite(drone.confidence)
        ? `DRONE${drone.id ? ` #${drone.id}` : ""} ${Math.round(drone.confidence * 100)}%${drone.tracking ? " · tracking" : ""}`
        : "None detected";
  const history = Array.isArray(vision.detection_history) ? vision.detection_history : [];
  const locks = history.filter((item) => item.event === "lock").slice(-8).reverse();
  byId("detections").replaceChildren(...locks.map((item) => {
    const row = document.createElement("li");
    const time = document.createElement("time");
    time.dateTime = item.at;
    time.textContent = new Date(item.at).toLocaleTimeString();
    const label = `DRONE #${item.id} · ${Math.round((item.confidence || 0) * 100)}%` +
      (Number.isFinite(item.range_m) ? ` · ~${item.range_m.toFixed(0)} m` : "") +
      (Number.isFinite(item.bearing_deg) ? ` · ${item.bearing_deg.toFixed(0)}°` : "");
    row.append(time, item.snapshot
      ? Object.assign(document.createElement("a"), {textContent: label, href: `/detections/${encodeURIComponent(item.snapshot)}`, target: "_blank", rel: "noopener"})
      : label);
    return row;
  }));
  byId("detections-empty").hidden = locks.length > 0;
  byId("stream").textContent = vision.publish_error || ({
    publishing: "Publishing", connecting: "Connecting", "local recognition": "Local only",
    stopped: "Stopped", stale: "Telemetry stale", idle: "Awaiting publisher telemetry",
  }[vision.status] || "Unknown");
  if (showBench) renderBench(status);
  const events = showBench ? status.events : status.events.filter((event) => event.message.startsWith("Recognition "));
  byId("events").replaceChildren(...events.map((event) => {
    const row = document.createElement("li");
    const time = document.createElement("time");
    time.dateTime = event.timestamp;
    time.textContent = new Date(event.timestamp).toLocaleTimeString();
    row.append(time, showBench ? event.message : event.message.replace(/^Recognition /, "Webcam "));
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
    connection("mqtt", false);
    connection("esp32", false);
    for (const button of relayButtons) button.disabled = true;
    byId("distance").textContent = "—";
    byId("distance-panel").hidden = true;
    byId("sensor").textContent = "Sensor data unavailable";
    byId("relay").textContent = "—";
    byId("fps").textContent = "—";
    byId("objects").textContent = "—";
    byId("vision").textContent = "Unavailable";
    byId("stream").textContent = "Dashboard disconnected";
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
// Hand-placed vertical positions in percent of the prerecorded frame.
const visiblePasses = [
  [[0, 70], [1.15, 70], [2, 52], [3, 9], [3.25, 0]],
  [[6.65, 0], [7, 12], [8, 60], [9, 71], [10, 71]],
];
function placeFlightBox(seconds) {
  const pass = visiblePasses.find((points) => seconds >= points[0][0] && seconds <= points.at(-1)[0]);
  flightBox.hidden = !pass;
  if (!pass) return;
  const next = pass.findIndex(([time], index) => index > 0 && seconds <= time);
  const [start, top] = pass[next - 1];
  const [end, nextTop] = pass[next];
  flightBox.style.top = `${top + (nextTop - top) * (seconds - start) / (end - start)}%`;
}
for (const event of ["loadeddata", "seeked", "timeupdate"]) {
  replay.addEventListener(event, () => placeFlightBox(replay.currentTime));
}
if (replay.requestVideoFrameCallback) {
  const placeOnFrame = (_, frame) => {
    placeFlightBox(frame.mediaTime);
    replay.requestVideoFrameCallback(placeOnFrame);
  };
  replay.requestVideoFrameCallback(placeOnFrame);
}
