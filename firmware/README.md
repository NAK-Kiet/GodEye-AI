# ESP32 bench setup

The bench build targets the ESP32 DevKit V1 with an ESP-WROOM-32 module and an HC-SR04. Windows enumerated the CH340 USB serial adapter on `COM9`. A read-only ROM probe identified an ESP32-D0WD-V3 revision 3.1 with 4 MB of flash. Confirm the port again after reconnecting USB. The configured relay module uses a SONGLE SRD-05VDC-SL-C relay. Its input voltage requirements and active polarity still need verification, so the firmware leaves relay arming disabled and does not drive GPIO 27.

| HC-SR04 connection | ESP32 DevKit V1 connection |
| --- | --- |
| VCC | Verified 5 V supply |
| GND | Shared ground |
| TRIG | GPIO 25 |
| ECHO | Through 1 kΩ to the GPIO 26 node. Connect 1.8 kΩ from that node to GND. |

At a 5.0 V ECHO high, the divider nominally produces 3.21 V. Verify the resistor orientation and divider-node peak before attaching GPIO 26. The sensor alone is sufficient for the first bench test. Keep the relay module and indicator disconnected. [HC-SR04 datasheet](https://www.mouser.com/datasheet/2/813/HCSR04-1022824.pdf) · [ESP32-WROOM-32 electrical characteristics](https://documentation.espressif.com/esp32-wroom-32_datasheet_en.pdf#page=26)

```mermaid
flowchart LR
    ESP[ESP32 board]
    U[Ultrasonic module]
    R[Relay module]
    I[Fused low-voltage indicator supply and indicator]
    ESP -->|GPIO 25 to TRIG| U
    U -->|ECHO through 1 kΩ to GPIO 26, with 1.8 kΩ to GND| ESP
    ESP -.->|Reserved GPIO 27 with verified interface in a later test| R
    R -->|COM and normally-open contacts in series| I
```

For the later relay test, verify the assembled module’s input high and low thresholds, current, active polarity, supply, isolation wiring, and reset behavior. The relay part number describes the coil and contacts. The assembled module’s input circuit determines GPIO compatibility. Fit suitable inactive bias and verify the relay stays OFF before GPIO initialization. Use normally-open contacts and a low-voltage DC indicator with a current-limited supply.

## Configure and provision

Use the workspace ESP-IDF 5.4.4 installation. From the project root in PowerShell:

```powershell
$env:IDF_TOOLS_PATH = Join-Path $PWD '.firmware-tools'
$env:Path = "$(Join-Path $env:IDF_TOOLS_PATH 'python_env/idf5.4_py3.12_env/Scripts');$env:Path"
& .\.firmware-tools\idf\export.ps1
Set-Location firmware
idf.py build
python provision.py --list
```

The checked-in defaults select `esp32` and GPIOs 25, 26 and 27. If reusing a generated `sdkconfig`, verify the effective values and disabled relay arming before building or flashing. After upload approval and port confirmation, run `idf.py -p COM9 flash`, then `idf.py -p COM9 monitor`. Exit the monitor with Ctrl+]. Start with two flat targets seated at measured distances, such as 20 cm and 50 cm from the sensor face. Serial output is available even with blank NVS or no network and reports `ok`, `no_echo`, or `out_of_range`. Record several samples per placement and compare them with the measured distances before testing MQTT.

Close the serial monitor before checking provisioning. In the ESP-IDF environment, run `python provision.py --port COM9 --check` to verify the USB handshake without sending credentials. For provisioning, run `python provision.py --port COM9`. It verifies that the firmware is accepting initial provisioning, reads approved environment variables or uses masked prompts, sends values over USB, and waits for an NVS commit acknowledgement and reboot. Use `SKYWATCH_WIFI_SSID`, `SKYWATCH_WIFI_PASSWORD`, and `SKYWATCH_MQTT_PASSWORD`. The tool creates no credential files and the firmware does not echo values to the monitor. Provision over a trusted direct USB connection. This bench build uses ordinary NVS, so someone with physical flash access may recover the stored credentials. Existing complete credentials disable the initial provisioning listener. Preserve valid board data when planning credential rotation or a new partition layout.

Reopen the monitor and look for `Wi-Fi station received an address` and `Factory-AIoT MQTT authenticated`. ESP-MQTT uses WSS with certificate validation. In the main project root, run `start.ps1 -Mode Local -ConnectMqtt` after stopping any existing dashboard instance. It connects to the existing Factory-AIoT broker while keeping camera recognition local. Verify a fresh reading in the ultrasonic panel and compare it with the serial measurement. Radar markers remain simulated.

## Acceptance checks on the physical bench

1. Complete USB-only ultrasonic acceptance and the authenticated MQTT comparison. Record the measured and reference distances, including a no-echo case.
2. For a later, separately armed relay test, measure its input at boot and after reset before installing the indicator. Confirm that the coil and normally-open contact remain inactive.
3. Attach the low-voltage indicator. Confirm the ON and OFF controls, GPIO feedback, actual contact state and visible load behavior.
4. Disconnect Wi-Fi and test broker loss. Verify that the indicator goes OFF after the firmware detects loss. Also verify the independent 15-second ON limit, including during an unresponsive broker.
5. Restore the network. Confirm that telemetry resumes and the indicator remains OFF until a fresh manual ON command.

Use [Espressif’s NVS partition generator documentation](https://docs.espressif.com/projects/esp-idf/en/v5.4.4/esp32/api-reference/storage/nvs_partition_gen.html) for provisioning syntax appropriate to the installed IDF and device.
