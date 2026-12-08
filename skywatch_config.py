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
