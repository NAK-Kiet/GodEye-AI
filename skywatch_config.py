"""Factory-AIoT configuration and GODEYE AI's proposed device contract."""
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
FACTORY_DASHBOARD = "https://iot.kh-drdc.com/?dashboardId=13"
WEBRTC = "https://iot-webrtc.kh-drdc.com/factory.io/Kaine/esp32_object_detechtion"
MQTT_HOST = "iot-mqtt-broker.kh-drdc.com"
MQTT_USERNAME = "Kaine"
SENSOR_TOPIC = "factory.io/Kaine/esp32_ultrasonic"
DEVICE_TOPIC = "factory.io/Kaine/skywatch/device/status"
RELAY_COMMAND = "factory.io/Kaine/skywatch/relay/set"
RELAY_STATE = "factory.io/Kaine/skywatch/relay/state"

# Vision/tracking runtime knobs (env-overridable; consumed by vision.py / recognize.py).
# Defaults preserve existing behavior.
VISION_DEFAULTS = {
    "SKYWATCH_COAST_FRAMES": "8",
    "SKYWATCH_DETECT_STRIDE": "1",
    "SKYWATCH_HFOV_DEG": "70",
    "SKYWATCH_VFOV_DEG": "43",
}
