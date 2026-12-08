"use strict";

const canvas = document.getElementById("radar");
const context = canvas.getContext("2d");
const markers = [{range: 38, heading: 35}, {range: 72, heading: 122}, {range: 143, heading: 251}];
const fullTurn = 2 * Math.PI;
const rangeInput = document.getElementById("range");
let paused = matchMedia("(prefers-reduced-motion: reduce)").matches;
let phase = 0;
let previous = 0;
document.getElementById("scan").textContent = paused ? "Resume scan" : "Pause scan";
document.getElementById("scan").addEventListener("click", (event) => {
  paused = !paused;
  event.currentTarget.textContent = paused ? "Resume scan" : "Pause scan";
});

function paint(now) {
  if (!context) return;
  if (!paused && previous) phase = (phase + Math.min(now - previous, 50) / 5400 * fullTurn) % fullTurn;
  previous = now;
  const resolution = Math.round(canvas.clientWidth * Math.min(devicePixelRatio, 2));
  if (!resolution) {
    requestAnimationFrame(paint);
    return;
  }
  if (resolution && resolution !== canvas.width) canvas.width = canvas.height = resolution;
  const scale = canvas.width / 400;
  const range = Number(rangeInput.value);
  context.setTransform(scale, 0, 0, scale, 200 * scale, 200 * scale);
  context.clearRect(-200, -200, 400, 400);
  context.strokeStyle = "#3E6873";
  context.lineWidth = 1.25;
  for (let ring = 1; ring <= 4; ring++) {
    context.beginPath();
    context.arc(0, 0, ring * 40, 0, fullTurn);
    context.stroke();
  }
  for (let heading = 0; heading < 360; heading += 45) {
    const angle = (heading - 90) * Math.PI / 180;
    const x = Math.cos(angle);
    const y = Math.sin(angle);
    context.beginPath();
    context.moveTo(0, 0);
    context.lineTo(160 * x, 160 * y);
    context.stroke();
  }
  for (let trail = 22; trail > 0; trail--) {
    context.beginPath();
    context.moveTo(0, 0);
    context.arc(0, 0, 160, phase - trail * .035 - Math.PI / 2, phase - (trail - 1) * .035 - Math.PI / 2);
    context.fillStyle = `rgba(85, 214, 190, ${.32 * (23 - trail) / 22})`;
    context.fill();
  }
  context.beginPath();
  context.moveTo(0, 0);
  context.lineTo(160 * Math.sin(phase), -160 * Math.cos(phase));
  context.strokeStyle = "#55D6BE";
  context.stroke();

  context.fillStyle = "#E2E8F0";
  context.font = "600 14px 'JetBrains Mono', Consolas, monospace";
  context.textAlign = "center";
  context.textBaseline = "middle";
  for (let heading = 0; heading < 360; heading += 45) {
    const angle = (heading - 90) * Math.PI / 180;
    context.fillText(`${heading}°`, 181 * Math.cos(angle), 181 * Math.sin(angle));
  }
  context.textAlign = "left";
  for (let ring = 1; ring <= 4; ring++) {
    const label = `${range * ring / 4} m`;
    const y = ring * 40 - 10;
    context.fillStyle = "#0E1724";
    context.fillRect(7, y - 9, context.measureText(label).width + 8, 18);
    context.fillStyle = "#E2E8F0";
    context.fillText(label, 11, y);
  }
  for (const marker of markers) {
    if (marker.range > range) continue;
    const angle = (marker.heading - 90) * Math.PI / 180;
    const distance = marker.range / range * 160;
    context.beginPath();
    context.arc(distance * Math.cos(angle), distance * Math.sin(angle), 5, 0, fullTurn);
    context.fillStyle = "#F59E0B";
    context.fill();
    context.strokeStyle = "#0E1724";
    context.stroke();
  }
  requestAnimationFrame(paint);
}
requestAnimationFrame(paint);
