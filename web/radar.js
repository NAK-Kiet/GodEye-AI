"use strict";

const canvas = document.getElementById("radar");
const context = canvas.getContext("2d");
const markers = [{range: 38, heading: 35}, {range: 72, heading: 122}, {range: 143, heading: 251}];
const fullTurn = 2 * Math.PI;
const motion = matchMedia("(prefers-reduced-motion: reduce)");
let paused = motion.matches;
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
  const range = Number(document.getElementById("range").value);
  context.setTransform(scale, 0, 0, scale, 200 * scale, 200 * scale);
  context.clearRect(-200, -200, 400, 400);
  context.strokeStyle = "#243447";
  context.fillStyle = "#94A3B8";
  context.font = "12px 'JetBrains Mono', Consolas, monospace";
  for (let ring = 1; ring <= 4; ring++) {
    context.beginPath();
    context.arc(0, 0, ring * 40, 0, fullTurn);
    context.stroke();
    context.fillText(`${range * ring / 4} m`, 6, ring * 40 - 5);
  }
  for (let heading = 0; heading < 360; heading += 45) {
    const angle = (heading - 90) * Math.PI / 180;
    const x = Math.cos(angle);
    const y = Math.sin(angle);
    context.beginPath();
    context.moveTo(0, 0);
    context.lineTo(160 * x, 160 * y);
    context.stroke();
    context.fillText(`${heading}°`, 178 * x - 12, 178 * y + 4);
  }
  for (let trail = 22; trail > 0; trail--) {
    context.beginPath();
    context.moveTo(0, 0);
    context.arc(0, 0, 160, phase - trail * .035 - Math.PI / 2, phase - (trail - 1) * .035 - Math.PI / 2);
    context.fillStyle = `rgba(85, 214, 190, ${.22 * (23 - trail) / 22})`;
    context.fill();
  }
  for (const marker of markers) {
    if (marker.range > range) continue;
    const angle = (marker.heading - 90) * Math.PI / 180;
    const distance = marker.range / range * 160;
    context.beginPath();
    context.arc(distance * Math.cos(angle), distance * Math.sin(angle), 4, 0, fullTurn);
    context.fillStyle = "#F59E0B";
    context.fill();
  }
  requestAnimationFrame(paint);
}
requestAnimationFrame(paint);
