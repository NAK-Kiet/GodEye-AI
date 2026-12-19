"""Optional non-blocking closed-loop targeting outputs.

Disabled by default. Supports:
- MAVLink velocity/yaw-rate setpoints (pymavlink) when SKYWATCH_MAVLINK_URI is set.
- Lightweight UDP/JSON gimbal target packets when SKYWATCH_GIMBAL_UDP or
  SKYWATCH_GIMBAL_MQTT_TOPIC is set.

All outputs are best-effort and never raise into the vision loop.
"""
from __future__ import annotations

import json
import math
import os
import socket
import threading
import time
from typing import Any

try:
    from pymavlink import mavutil  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    mavutil = None


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return float(default)


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off", ""}


def _clamp(value: float, limit: float) -> float:
    limit = abs(float(limit))
    return max(-limit, min(limit, float(value)))


class PIDAxis:
    def __init__(self, kp: float, ki: float = 0.0, kd: float = 0.0, output_limit: float = 1.0):
        self.kp = float(kp)
        self.ki = float(ki)
        self.kd = float(kd)
        self.output_limit = abs(float(output_limit))
        self._integral = 0.0
        self._last_error = 0.0
        self._last_t: float | None = None

    def reset(self) -> None:
        self._integral = 0.0
        self._last_error = 0.0
        self._last_t = None

    def step(self, error: float, now: float) -> float:
        error = float(error)
        if self._last_t is None:
            dt = 0.0
        else:
            dt = max(1e-3, min(float(now) - self._last_t, 0.5))
        self._integral += error * dt
        # anti-windup
        if self.ki > 0 and self.output_limit > 0:
            i_limit = self.output_limit / max(self.ki, 1e-9)
            self._integral = max(-i_limit, min(i_limit, self._integral))
        derivative = ((error - self._last_error) / dt) if dt > 0 else 0.0
        output = (self.kp * error) + (self.ki * self._integral) + (self.kd * derivative)
        self._last_error = error
        self._last_t = float(now)
        return _clamp(output, self.output_limit)


class GuidanceController:
    """Computes body-frame velocity/yaw-rate commands from crosshair error."""

    def __init__(
        self,
        *,
        kp_x: float = 0.8,
        kp_y: float = 0.8,
        kd_x: float = 0.05,
        kd_y: float = 0.05,
        max_vx_m_s: float = 1.0,
        max_vy_m_s: float = 1.0,
        max_yaw_rate_rad_s: float = 0.7,
        deadband: float = 0.02,
        fail_safe_ms: int = 250,
    ):
        self.deadband = abs(float(deadband))
        self.fail_safe_s = max(0.0, float(fail_safe_ms) / 1000.0)
        self.max_vx_m_s = abs(float(max_vx_m_s))
        self.max_vy_m_s = abs(float(max_vy_m_s))
        self.max_yaw_rate_rad_s = abs(float(max_yaw_rate_rad_s))
        self.pid_vy = PIDAxis(kp_x, kd=kd_x, output_limit=self.max_vy_m_s)  # err_x -> lateral
        self.pid_vx = PIDAxis(kp_y, kd=kd_y, output_limit=self.max_vx_m_s)  # err_y -> forward/back
        self.pid_yaw = PIDAxis(kp_x * 0.8, kd=kd_x * 0.5, output_limit=self.max_yaw_rate_rad_s)
        self._last_good_t: float | None = None

    def _dead(self, value: float) -> float:
        return 0.0 if abs(value) < self.deadband else float(value)

    def reset(self) -> None:
        self.pid_vx.reset()
        self.pid_vy.reset()
        self.pid_yaw.reset()
        self._last_good_t = None

    def update(self, track_state: dict[str, Any] | None, now: float | None = None) -> dict[str, Any]:
        now = time.monotonic() if now is None else float(now)
        state = track_state or {}
        locked = bool(state.get("locked"))
        coasting = bool(state.get("coasting"))
        visible = bool(state.get("visible"))
        active = visible or coasting
        err = state.get("crosshair_error") if isinstance(state.get("crosshair_error"), dict) else None
        if active and err is not None:
            self._last_good_t = now
            err_x = self._dead(float(err.get("x", 0.0) or 0.0))
            err_y = self._dead(float(err.get("y", 0.0) or 0.0))
            # Normalized image error -> body-frame command:
            # +err_x (target right of center) => +vy/right and +yaw right.
            # +err_y (target below center)    => -vx/backward (conservative).
            vy = self.pid_vy.step(err_x, now)
            vx = -self.pid_vx.step(err_y, now)
            yaw_rate = self.pid_yaw.step(err_x, now)
            mode = "COASTING" if coasting and not locked else "LOCKED"
            return {
                "active": True,
                "locked": locked,
                "coasting": coasting,
                "mode": mode,
                "err_x": err_x,
                "err_y": err_y,
                "vx_m_s": round(_clamp(vx, self.max_vx_m_s), 4),
                "vy_m_s": round(_clamp(vy, self.max_vy_m_s), 4),
                "vz_m_s": 0.0,
                "yaw_rate_rad_s": round(_clamp(yaw_rate, self.max_yaw_rate_rad_s), 4),
                "fail_safe": False,
            }

        # Fail-safe: after timeout, force zero velocity hold.
        if self._last_good_t is not None and (now - self._last_good_t) <= self.fail_safe_s:
            # brief hold window already expired? no: within window we still command zero.
            pass
        self.reset()
        return {
            "active": False,
            "locked": False,
            "coasting": False,
            "mode": "HOLD",
            "err_x": 0.0,
            "err_y": 0.0,
            "vx_m_s": 0.0,
            "vy_m_s": 0.0,
            "vz_m_s": 0.0,
            "yaw_rate_rad_s": 0.0,
            "fail_safe": True,
        }


class _MavlinkOutput:
    def __init__(self, uri: str):
        self.uri = uri
        self.master = None
        self._lock = threading.Lock()

    def connect(self) -> bool:
        if mavutil is None:
            return False
        try:
            self.master = mavutil.mavlink_connection(self.uri)
            return True
        except Exception:
            self.master = None
            return False

    def send_velocity(self, cmd: dict[str, Any]) -> None:
        master = self.master
        if master is None:
            return
        # MAV_FRAME_BODY_NED: vx forward, vy right, vz down, yaw_rate rad/s
        # type_mask bits: ignore pos(1,2,4), accel(64,128,256), yaw(1024) -> use vel+yaw_rate
        type_mask = 0b0000_0111_0000_0111  # 0x0707 ignore px,py,pz,ax,ay,az,yaw
        # keep yaw_rate (bit 10 = 0), ignore yaw (bit 9 = 1)
        type_mask = (1 | 2 | 4 | 64 | 128 | 256 | 1024)
        try:
            with self._lock:
                master.mav.set_position_target_local_ned_send(
                    int(time.time() * 1000) & 0xFFFFFFFF,
                    1, 1,
                    mavutil.mavlink.MAV_FRAME_BODY_NED,
                    type_mask,
                    0, 0, 0,
                    float(cmd.get("vx_m_s", 0.0)),
                    float(cmd.get("vy_m_s", 0.0)),
                    float(cmd.get("vz_m_s", 0.0)),
                    0, 0, 0,
                    0.0,
                    float(cmd.get("yaw_rate_rad_s", 0.0)),
                )
        except Exception:
            # Keep vision loop alive; connection may recover on next process restart.
            self.master = None

    def close(self) -> None:
        master = self.master
        self.master = None
        try:
            if master is not None:
                master.close()
        except Exception:
            pass


class _UdpJsonOutput:
    def __init__(self, target: str):
        self.host, self.port = self._parse(target)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setblocking(False)

    @staticmethod
    def _parse(target: str) -> tuple[str, int]:
        raw = str(target).strip()
        if raw.startswith("udp:"):
            raw = raw[4:]
        if "//" in raw:
            raw = raw.split("//", 1)[1]
        if ":" not in raw:
            return raw, 14555
        host, port = raw.rsplit(":", 1)
        try:
            return host or "127.0.0.1", int(port)
        except ValueError:
            return raw, 14555

    def send(self, payload: dict[str, Any]) -> None:
        try:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            self.sock.sendto(data, (self.host, self.port))
        except Exception:
            pass

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


class GuidanceOutput:
    """Non-blocking guidance output dispatcher."""

    def __init__(
        self,
        *,
        mavlink_uri: str | None = None,
        gimbal_udp: str | None = None,
        mqtt_topic: str | None = None,
        mqtt_publish=None,
        controller: GuidanceController | None = None,
    ):
        self.controller = controller or GuidanceController(
            kp_x=_env_float("SKYWATCH_GUIDE_KP_X", 0.8),
            kp_y=_env_float("SKYWATCH_GUIDE_KP_Y", 0.8),
            kd_x=_env_float("SKYWATCH_GUIDE_KD_X", 0.05),
            kd_y=_env_float("SKYWATCH_GUIDE_KD_Y", 0.05),
            max_vx_m_s=_env_float("SKYWATCH_GUIDE_MAX_VX_M_S", 1.0),
            max_vy_m_s=_env_float("SKYWATCH_GUIDE_MAX_VY_M_S", 1.0),
            max_yaw_rate_rad_s=_env_float("SKYWATCH_GUIDE_MAX_YAW_RAD_S", 0.7),
            deadband=_env_float("SKYWATCH_GUIDE_DEADBAND", 0.02),
            fail_safe_ms=int(_env_float("SKYWATCH_GUIDE_FAILSAFE_MS", 250)),
        )
        self._mav = _MavlinkOutput(mavlink_uri) if mavlink_uri else None
        if self._mav and not self._mav.connect():
            self._mav = None
        self._udp = _UdpJsonOutput(gimbal_udp) if gimbal_udp else None
        self._mqtt_topic = mqtt_topic
        self._mqtt_publish = mqtt_publish
        self._queue: "queue.Queue[dict[str, Any]] | None" = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._last_sent_t = 0.0
        self._min_interval = 0.02  # 50 Hz max
        import queue
        self._queue = queue.Queue(maxsize=1)
        self._thread = threading.Thread(target=self._run, name="guidance-out", daemon=True)
        self._thread.start()

    @classmethod
    def from_env(cls, *, mqtt_publish=None) -> "GuidanceOutput | None":
        mav = os.environ.get("SKYWATCH_MAVLINK_URI", "").strip()
        gimbal = os.environ.get("SKYWATCH_GIMBAL_UDP", "").strip()
        topic = os.environ.get("SKYWATCH_GIMBAL_MQTT_TOPIC", "").strip()
        enabled = _env_bool("SKYWATCH_GUIDANCE_ENABLED", False) or bool(mav or gimbal or topic)
        if not enabled:
            return None
        return cls(mavlink_uri=mav or None, gimbal_udp=gimbal or None, mqtt_topic=topic or None, mqtt_publish=mqtt_publish)

    def _run(self) -> None:
        assert self._queue is not None
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.1)
            except Exception:
                continue
            try:
                self._send(item)
            except Exception:
                pass

    def _send(self, payload: dict[str, Any]) -> None:
        if self._mav is not None:
            self._mav.send_velocity(payload["command"])
        gimbal_payload = payload["gimbal"]
        if self._udp is not None:
            self._udp.send(gimbal_payload)
        if self._mqtt_topic and self._mqtt_publish is not None:
            try:
                self._mqtt_publish(self._mqtt_topic, json.dumps(gimbal_payload, separators=(",", ":")))
            except Exception:
                pass

    def publish(self, track_state: dict[str, Any] | None, *, latency_ms: float | None = None, now: float | None = None) -> dict[str, Any] | None:
        now_mono = time.monotonic() if now is None else float(now)
        if (now_mono - self._last_sent_t) < self._min_interval:
            return None
        cmd = self.controller.update(track_state, now=now_mono)
        state = track_state or {}
        gimbal = {
            "locked": bool(state.get("locked")),
            "coasting": bool(state.get("coasting")),
            "err_x": round(float((state.get("crosshair_error") or {}).get("x", 0.0) or 0.0), 5),
            "err_y": round(float((state.get("crosshair_error") or {}).get("y", 0.0) or 0.0), 5),
            "az_deg": round(float((state.get("angular_error_deg") or {}).get("azimuth", 0.0) or 0.0), 4),
            "el_deg": round(float((state.get("angular_error_deg") or {}).get("elevation", 0.0) or 0.0), 4),
            "latency_ms": None if latency_ms is None else round(float(latency_ms), 2),
            "mode": cmd.get("mode", "HOLD"),
        }
        payload = {"command": cmd, "gimbal": gimbal}
        self._last_sent_t = now_mono
        if self._queue is not None:
            try:
                if self._queue.full():
                    _ = self._queue.get_nowait()
            except Exception:
                pass
            try:
                self._queue.put_nowait(payload)
            except Exception:
                pass
        return payload

    def close(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        if self._mav is not None:
            self._mav.close()
        if self._udp is not None:
            self._udp.close()
