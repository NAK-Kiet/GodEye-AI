"""Own, start and supervise the GODEYE AI services on Windows."""
import argparse
from contextlib import ExitStack
import _thread
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import runpy
import socket
import subprocess
import sys
import threading
import time

import psutil

import camera
from process_guard import exclusive_file, own_windows_job
from skywatch_config import ROOT, RUNTIME
from stream_tools import utc_now, write_json

PASSWORDS = ("SKYWATCH_RTSP_PASSWORD", "SKYWATCH_MQTT_PASSWORD")


def run_child():
    import ctypes
    from ctypes import wintypes
    import msvcrt

    module = sys.argv[2]
    sys.argv = [module, *sys.argv[3:]]
    pipe = msvcrt.get_osfhandle(sys.stdin.fileno())
    peek = ctypes.WinDLL("kernel32").PeekNamedPipe
    peek.argtypes = (wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                     ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)

    def stop_on_eof():
        # A blocking CRT read holds the stdin lock during NumPy initialization.
        while peek(pipe, None, 0, None, None, None):
            time.sleep(0.2)
        _thread.interrupt_main()

    threading.Thread(target=stop_on_eof, daemon=True).start()
    try:
        runpy.run_module(module, run_name="__main__")
    except KeyboardInterrupt:
        pass


def get(port, route):
    client = HTTPConnection("127.0.0.1", port, timeout=1)
    try:
        client.request("GET", route)
        response = client.getresponse()
        return response.status, response.read()
    finally:
        client.close()


def status(port):
    code, body = get(port, "/api/status")
    if code != 200:
        raise RuntimeError(f"Dashboard status returned HTTP {code}")
    return json.loads(body)


def radar_status(path):
    try:
        state = json.loads((RUNTIME / "radar-stream.json").read_text(encoding="utf-8"))
        if state["path"] == path and abs(time.time() - state["updated"]) < 5:
            return state
    except (OSError, ValueError, KeyError):
        pass
    return {}


def require_port_free(port):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            raise RuntimeError(f"Port {port} is already in use. Stop the existing service first.") from None


def watch(children, parent):
    if parent and not parent.is_running():
        raise KeyboardInterrupt
    for name, child in children.items():
        if child.poll() is not None:
            raise RuntimeError(f"{name} exited with status {child.returncode}. See runtime/{name}.log.")


def stop_child(child):
    if child.poll() is None:
        try:
            child.stdin.close()
        except OSError:
            pass
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            print("Service shutdown timed out; the Windows job will release remaining processes.", flush=True)
    elif child.stdin:
        child.stdin.close()


def start_child(scope, module, password, arguments):
    environment = os.environ.copy()
    if password[1]:
        environment[password[0]] = password[1]
    log = scope.enter_context((RUNTIME / f"{module}.log").open("wb"))
    proc = subprocess.Popen(
        [sys.executable, "-u", "-B", str(Path(__file__).resolve()), "--child", module, *arguments],
        cwd=ROOT, env=environment, stdin=subprocess.PIPE, stdout=log,
        stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    scope.callback(stop_child, proc)
    return proc


def wait_ready(args, children, parent, started, require_camera=False):
    deadline = time.monotonic() + (30 if require_camera else 15)
    while time.monotonic() < deadline:
        watch(children, parent)
        try:
            state = status(args.port)
            if not require_camera:
                return state
            vision = state["vision"]
            if vision.get("updated", 0) >= started and vision.get("capture_frames", 0) > 0:
                if get(args.port, "/api/preview")[0] == 200:
                    return state
        except OSError:
            pass
        time.sleep(0.3)
    detail = "Integrated Webcam" if require_camera else "Dashboard"
    raise RuntimeError(f"{detail} readiness timed out. See runtime/dashboard.log and runtime/recognize.log.")


def validate_live(args, children, parent):
    """Measure a continuous annotated run before testing owned-child recovery."""
    scope = "camera and simulated radar" if args.radar_stream_path else "camera"
    print(f"Measuring 600 continuous seconds of remote publishing for {scope}.", flush=True)
    report = {"samples": [], "recovery": [], "playback_verified": False,
              "longest_continuous_seconds": 0, "passed": False}
    current = None
    start = last_advance = time.monotonic()
    previous_frame = 0
    previous_radar_frame = 0
    continuity = 0.0
    previous_cpu = {}
    previous_tree_cpu = {}
    last_cpu_at = start
    deadline = start + 730
    try:
        while time.monotonic() < deadline:
            watch(children, parent)
            sample = status(args.port)
            vision = sample["vision"]
            encoder = vision.get("encoder", {})
            frame = int(encoder.get("frame", 0))
            pair = (vision.get("encoder_pid"), vision.get("tunnel_pid"))
            radar = radar_status(args.radar_stream_path) if args.radar_stream_path else {}
            radar_frame = int(radar.get("encoder", {}).get("frame", 0))
            radar_pair = (radar.get("encoder_pid"), radar.get("tunnel_pid"))
            session = pair + radar_pair if args.radar_stream_path else pair
            now = time.monotonic()
            both_sending = vision["status"] == "publishing" and (
                not args.radar_stream_path or radar.get("publishing"))
            if not both_sending or now - last_advance > 5:
                current = None
                continuity = 0
            if both_sending and all(session) and frame and (radar_frame or not args.radar_stream_path):
                if current != session:
                    current, begin, previous_frame, previous_radar_frame = session, now, 0, 0
                    continuity = 0
                if frame > previous_frame and (not args.radar_stream_path or radar_frame > previous_radar_frame):
                    last_advance, previous_frame, previous_radar_frame = now, frame, radar_frame
                    continuity = now - begin
                    report["longest_continuous_seconds"] = max(
                        report["longest_continuous_seconds"], round(continuity, 3))
                    cpu = {}
                    values = {}
                    for name, pid in zip(("encoder", "tunnel"), pair):
                        try:
                            usage = psutil.Process(pid).cpu_times()
                        except psutil.Error:
                            continue
                        values[pid] = usage.user + usage.system
                        if pid in previous_cpu and now > last_cpu_at:
                            cpu[name] = round(100*(values[pid]-previous_cpu[pid])/(now-last_cpu_at), 2)
                    tree = {}
                    rss = 0
                    owner = psutil.Process()
                    for process in [owner, *owner.children(recursive=True)]:
                        try:
                            usage = process.cpu_times()
                            tree[process.pid] = usage.user + usage.system
                            rss += process.memory_info().rss
                        except psutil.Error:
                            continue
                    tree_cpu = (round(100*sum(value-previous_tree_cpu[pid] for pid, value in tree.items()
                                              if pid in previous_tree_cpu)/(now-last_cpu_at), 2)
                                if previous_tree_cpu and now > last_cpu_at else None)
                    previous_tree_cpu = tree
                    previous_cpu, last_cpu_at = values, now
                    report["samples"].append({"timestamp": utc_now(), "continuous_seconds": round(continuity, 3),
                                              "capture_fps": vision.get("fps"), "encoder": encoder,
                                              "capture_skips": vision.get("dropped_input_frames"),
                                              "encoder_queue_drops": vision.get("encoder_queue_drops"),
                                              "radar": radar,
                                              "rtsp_reconnects": vision.get("rtsp_reconnects"),
                                              "encoder_pid": pair[0], "tunnel_pid": pair[1],
                                              "one_core_cpu_percent": cpu, "retries": vision.get("retries"),
                                              "process_tree_cpu_one_core_percent": tree_cpu,
                                              "process_tree_working_set_mib": round(rss/1048576, 2),
                                              "mqtt_subscribed": sample.get("mqtt_subscribed", False)})
                    if continuity >= 600:
                        break
            time.sleep(1)
        if continuity < 600:
            raise RuntimeError("No uninterrupted ten-minute publishing interval was observed.")
        report["continuous_seconds"] = round(continuity, 3)
        report["mqtt_subscribed"] = sample.get("mqtt_subscribed", False)
        report["sensor_received"] = bool(sample.get("sensor"))
        for target in ("encoder_pid", "tunnel_pid"):
            old = status(args.port)["vision"]
            pid = old.get(target)
            owned = {process.pid for process in psutil.Process(children["recognize"].pid).children(recursive=True)}
            if pid not in owned:
                raise RuntimeError("Unable to confirm that the recovery-test process belongs to this launcher.")
            began = time.monotonic()
            psutil.Process(pid).terminate()
            while time.monotonic() - began <= 55:
                watch(children, parent)
                latest = status(args.port)["vision"]
                if (latest["status"] == "publishing" and latest.get(target) not in (None, pid)
                        and latest.get("encoder_pid") != old.get("encoder_pid")):
                    report["recovery"].append({"target": target, "seconds": round(time.monotonic()-began, 3)})
                    break
                time.sleep(0.3)
            else:
                raise RuntimeError(f"Annotated publishing did not recover after stopping {target}.")
        report["passed"] = not args.connect_mqtt or report["mqtt_subscribed"]
        print(f"Live validation report: {RUNTIME / 'live-validation.json'}", flush=True)
        if not report["passed"]:
            raise RuntimeError("Publisher tests finished, but MQTT topic subscriptions were not confirmed.")
    finally:
        write_json(RUNTIME / "live-validation.json", report)


def launch(args):
    rtsp, mqtt = (os.environ.pop(name, "") for name in PASSWORDS)
    mqtt_enabled = args.connect_mqtt
    if args.mode == "live" and not rtsp:
        raise RuntimeError("Live mode requires the Factory-AIoT RTSP password.")
    if mqtt_enabled and not mqtt:
        raise RuntimeError("Factory-AIoT MQTT needs SKYWATCH_MQTT_PASSWORD.")
    if args.radar_stream_path:
        from radar_stream import RADAR_PORT, validate_path
        if args.mode != "live":
            raise RuntimeError("The radar RTSP stream requires live mode.")
        try:
            validate_path(args.radar_stream_path)
        except ValueError as error:
            raise RuntimeError(str(error)) from None
    parent = psutil.Process(args.parent) if args.parent else None
    try:
        own_windows_job()
    except OSError as error:
        raise RuntimeError(f"Could not create the Windows process cleanup job ({error.winerror}).") from None
    with exclusive_file(RUNTIME / "launcher.lock", "GODEYE AI launcher"):
        require_port_free(args.port)
        if args.radar_stream_path:
            require_port_free(RADAR_PORT)
        if camera.port_is_open():
            raise RuntimeError(f"Port {camera.LOCAL_PORT} is active. Stop the existing publisher first.")
        with exclusive_file(RUNTIME / "webcam.lock", "Integrated Webcam recognition"):
            (RUNTIME / "preview.jpg").unlink(missing_ok=True)
        children = {}
        started = time.time()
        with ExitStack() as scope:
            children["dashboard"] = start_child(
                scope, "dashboard", (PASSWORDS[1], mqtt if mqtt_enabled else ""),
                ["--port", str(args.port)])
            wait_ready(args, children, parent, started)
            children["recognize"] = start_child(
                scope, "recognize", (PASSWORDS[0], rtsp if args.mode == "live" else ""),
                (["--publish"] if args.mode == "live" else []) +
                ([] if args.recognize else ["--webcam-only"]) +
                (["--model", args.model] if args.model else []))
            if args.radar_stream_path:
                children["radar_stream"] = start_child(
                    scope, "radar_stream", (PASSWORDS[0], rtsp), [args.radar_stream_path])
            del rtsp, mqtt
            state = wait_ready(args, children, parent, started, require_camera=True)
            url = f"http://127.0.0.1:{args.port}/" + ("?bench=1" if mqtt_enabled else "")
            print(f"GODEYE AI {args.mode} dashboard: {url}   |   Ctrl+C to stop", flush=True)
            if mqtt_enabled:
                print(f"Factory-AIoT MQTT: {'connected' if state['mqtt'] else 'connecting'}", flush=True)
            if not args.no_browser:
                try:
                    os.startfile(url)
                except OSError:
                    print(f"Open {url} in your browser.", flush=True)
            if args.validate_live:
                validate_live(args, children, parent)
                return
            end = time.monotonic() + args.run_seconds if args.run_seconds else float("inf")
            reported_publish = None
            reported_radar = None
            published = False
            radar_published = False
            while time.monotonic() < end:
                watch(children, parent)
                if args.mode == "live":
                    try:
                        vision = status(args.port)["vision"]
                    except OSError:
                        vision = {}
                    sending = vision.get("status") == "publishing"
                    disconnect = vision.get("rtsp_last_disconnect")
                    current = vision.get("publish_error") or (
                        "sending annotated frames" if sending else
                        f"reconnecting after {disconnect}" if disconnect else "connecting")
                    published |= sending
                    if current != reported_publish:
                        print(f"Factory-AIoT RTSP: {current}", flush=True)
                        reported_publish = current
                    if args.radar_stream_path:
                        radar = radar_status(args.radar_stream_path)
                        radar_published |= bool(radar.get("publishing"))
                        current_radar = radar.get("error") or (
                            "sending simulated frames" if radar.get("publishing") else
                            radar.get("last_disconnect") or "connecting")
                        if current_radar != reported_radar:
                            print(f"Factory-AIoT radar: {current_radar}", flush=True)
                            reported_radar = current_radar
                time.sleep(0.4)
            if args.mode == "live" and not published:
                raise RuntimeError("The local camera started, but no RTSP frames were published.")
            if args.radar_stream_path and not radar_published:
                raise RuntimeError("No simulated radar RTSP frames were published.")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        run_child()
    else:
        parser = argparse.ArgumentParser(description=__doc__)
        parser.add_argument("--mode", choices=("local", "live"), default="local")
        parser.add_argument("--parent", type=int)
        parser.add_argument("--port", type=int, default=8765)
        parser.add_argument("--run-seconds", type=int, default=0)
        parser.add_argument("--validate-live", action="store_true")
        parser.add_argument("--connect-mqtt", action="store_true")
        parser.add_argument("--radar-stream-path")
        parser.add_argument("--recognize", action="store_true")
        parser.add_argument("--model")
        parser.add_argument("--no-browser", action="store_true")
        try:
            launch(parser.parse_args())
        except KeyboardInterrupt:
            print("GODEYE AI stopped.", flush=True)
        except (OSError, RuntimeError, psutil.Error) as error:
            raise SystemExit(f"GODEYE AI startup or service error. {error}") from None
