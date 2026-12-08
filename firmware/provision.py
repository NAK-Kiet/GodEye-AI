"""Provision a fresh GODEYE AI device over its USB UART without a secret file."""
import argparse
from getpass import getpass
import json
import os
import sys
import time

import serial
from serial.tools import list_ports


def credentials():
    values = {}
    for key, name, label, minimum, maximum in (
        ("wifi_ssid", "SKYWATCH_WIFI_SSID", "Wi-Fi network name", 1, 32),
        ("wifi_password", "SKYWATCH_WIFI_PASSWORD", "Wi-Fi WPA2 password", 8, 63),
        ("mqtt_password", "SKYWATCH_MQTT_PASSWORD", "Factory-AIoT MQTT password", 1, 127),
    ):
        value = os.environ.pop(name, "")
        if not value:
            if not sys.stdin.isatty():
                raise ValueError(f"{name} must be supplied by the approved secret source.")
            value = getpass(f"{label}: ")
        if "\0" in value or not minimum <= len(value.encode("utf-8")) <= maximum:
            raise ValueError(f"{label} must be {minimum}–{maximum} UTF-8 bytes and contain no NUL.")
        values[key] = value
    payload = bytearray(b"SKYWATCH_PROVISION ")
    payload.extend(json.dumps(values, ensure_ascii=False, separators=(",", ":")).encode())
    payload.extend(b"\n")
    return payload


def wait_for(port, success, timeout, probe=None):
    deadline = time.monotonic() + timeout
    next_probe = 0
    while time.monotonic() < deadline:
        now = time.monotonic()
        if probe and now >= next_probe:
            port.write(probe)
            next_probe = now + 1
        response = port.read_until(size=512).strip()
        if response == success:
            return True
        if response == b"SKYWATCH_PROVISION_FAILED":
            raise RuntimeError("The board rejected provisioning or could not commit NVS.")
    return False


def provision(device, check_only=False):
    with serial.Serial(port=None, baudrate=115200, timeout=0.25, write_timeout=2) as port:
        port.port = device
        port.dtr = port.rts = False
        port.open()
        if not wait_for(port, b"SKYWATCH_USB_PROVISIONING_READY", 8, b"\nSKYWATCH_STATUS\n"):
            raise RuntimeError("No provisioning response. Verify the port, firmware, and whether NVS is already provisioned.")
        if check_only:
            print("Firmware acknowledged the USB status probe. Provisioning is ready.")
            return
        payload = credentials()
        try:
            port.write(payload)
            port.flush()
        finally:
            payload[:] = bytes(len(payload))
        if not wait_for(port, b"SKYWATCH_PROVISIONED", 10):
            raise RuntimeError("No confirmation from the board. Inspect the serial monitor before retrying.")
    print("Board confirmed NVS provisioning and requested a reboot.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group(required=True)
    options.add_argument("--list", action="store_true", help="List serial port names without opening a port")
    options.add_argument("--port", help="Provision the selected USB serial port")
    parser.add_argument("--check", action="store_true", help="Verify readiness without sending or requesting credentials")
    args = parser.parse_args()
    if args.check and not args.port:
        parser.error("--check requires --port")
    if args.list:
        for device in list_ports.comports():
            print(f"{device.device}: {device.description}")
    else:
        try:
            provision(args.port, args.check)
        except (RuntimeError, ValueError, OSError, serial.SerialException) as error:
            raise SystemExit(str(error)) from None
