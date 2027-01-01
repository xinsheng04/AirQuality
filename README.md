# CPC357 Project - Group Q

The ESP32 sends sensor readings over MQTT. The Python controller running in the cloud
chooses one output, the server records it in SQLite and publishes the command, and the
ESP32 acknowledges the output write. The dashboard shows both the command
and the latest matching acknowledgement, not measured fan rotation.

## Configuration

Edit [constants.json](./constants/constants.json) for application settings. Keep credentials
in the device's local `secrets.h` and the server's `.mqtt.env`, outside this file.

| Setting | What it controls |
|---|---|
| `pm25`, `traffic`, `clear_seconds` | Start and stop conditions, in µg/m³, vehicles and seconds |
| `high_humidity_percent`, `sensors` | Moderate warning and acceptable sensor ranges |
| `trend` | History window, maximum gap, required samples and span, forecast horizon |
| `outputs` | Command code, physical lamp, blinking and 8-bit PWM duty (0–255) |
| `telemetry` | MQTT topic prefix, protocol, sampling and freshness limits |
| `dashboard`, `server` | Polling, history, export limits, local ports and keepalive |
| `device` | ESP32 pins, sensor timing, blinking and broker connection |

Run these checks from the project root with Python 3.10+:

```bash
python3 -m util.demo
python3 -m util.generate_firmware --check
python3 -m unittest discover -s util -v
```

The Arduino IDE includes generated [constants.h](./constants/constants.h) from
the constants folder. If the header check reports a mismatch, run
`python3 -m util.generate_firmware`, keep the updated header in the constants folder,
then recompile and upload the firmware. PM thresholds alone need no firmware
rebuild. Restart the backend and reload open dashboards after editing settings.
If changing the topic prefix, also update the broker permissions in [live.acl](./live.acl).

### Ventilation rules

The PM trend uses the original 60-second window and 30-second projection.
The highest applicable demand wins. These are configurable tabletop demo values.

| Input | Automatic fan demand |
|---|---|
| Current PM2.5 or rising forecast from 50 through 150 µg/m³ | 70% |
| Current PM2.5 or rising forecast above 150 µg/m³ | 100% |
| 3–4, 5–7, or at least 8 vehicles | 40%, 70%, or 100% respectively |
| Temperature ≥34°C or ≥38°C | 40% or 70% respectively |
| No demand after running | 40% until PM ≤40 and count ≤2 for 20 seconds |
| Missing PM | Off, lamps off, trend reset, including in manual mode |

Negative occupancy is excluded. Missing temperature or RH disables rules requiring it.
The LEDs remain automatic. Red blinks at ≥40°C with RH ≤35% as an environmental
alert only. Otherwise severe measured PM gives steady red, RH >80% gives blinking
yellow, moderate measured PM or warmth gives yellow, and preventive ventilation
or recovery gives blinking green. Idle is green. This is not a fire detector.
Test motor startup at 40% on your own hardware. Duty cycle does not measure RPM.

### Dashboard fan control

Select Off, 40%, 70% or 100% to override fan duty on the next valid telemetry
cycle (normally 3 seconds). Auto returns to the current controller recommendation.
The last selection is shared across browsers, survives page closure and ESP32
reconnects, and resets to Auto on backend restart. The controller keeps forecasting
and updating recovery during manual operation. Manual Off can suppress even a
severe automatic demand. Keep this prototype behind the private SSH tunnel.
The device clears outputs on connection loss or stale commands (15 seconds).
The selection resumes when valid data returns.

The backend adds nullable AutoPWM, CommandPWM and ManualPWM columns to
AQ_Telemetry automatically. Values are 0–255. Null ManualPWM means Auto for new
rows. Earlier records have no PWM data. AQ_Decision.FanOn stores automatic demand.
Acknowledgements must match the issued PWM, LED and fan flag for the same boot
and sequence. CSV export includes all three PWM fields and the matching reply.

### Hardware and troubleshooting

Start with the tunnel empty and both IR gates clear. Occupancy is entries minus
exits. Gate blockage is reported as a sensor status; only more exits than
entries makes the occupancy unavailable to the controller. Clear the tunnel
and press EN to reset.

| Device | Breadboard connection (GPIO numbers in `device.pins`) |
|---|---|
| Entry / exit HW-201 | J17 / J16, active LOW |
| DHT11 / Plantower TXD | J13 / J14; leave the ESP32 PM UART TX unconnected |
| L298N fan enable | A14 to ENA, PWM with ENA jumper removed |
| Red / yellow / green LEDs | A12 / A17 / A18 |

For missing PM readings, check warm-up time and the Plantower UART connection.
For missing acknowledgements, compare `boot` and `seq` in Serial Monitor.
Under the configured prefix, the device publishes `telemetry`, receives
`command` (`boot:seq:M4:led:pwm`) and publishes `state`. The final field
is an independent decimal PWM duty from 0 to 255. Update both ends together.

The server exposes the dashboard at `/`, its active display settings at
`/constants.json`, newest readings first at `/api`, and oldest readings first
in `/recent.csv`. The page loads settings once, separately from telemetry.

## Installation, Setup and Execution Guide
### Important: TunnelAirQuality/secrets.h
The file above is not included in the gitHub repository as it includes sensitive information. Before executing any of the steps below, first create the file above, with the following structure:
```bash
#pragma once
constexpr char WIFI_NAME[] = "YOUR_WIFI_SSID";
constexpr char WIFI_PASS[] = "YOUR_WIFI_PASSWORD";
constexpr char BROKER[] = "34.126.122.148";
constexpr char MQTT_PASS[] = R"cfg(AirQuality2026)cfg";
constexpr char CA_CERT[] = R"pem(-----BEGIN CERTIFICATE-----
MIIDITCCAgmgAwIBAgIUZBZmiKpkgltGlswBfV8HgkaTvmIwDQYJKoZIhvcNAQEL
BQAwGDEWMBQGA1UEAwwNQWlyUXVhbGl0eS1DQTAeFw0yNjEyMTkxNjE0MDJaFw0z
NjEyMTYxNjE0MDJaMBgxFjAUBgNVBAMMDUFpclF1YWxpdHktQ0EwggEiMA0GCSqG
SIb3DQEBAQUAA4IBDwAwggEKAoIBAQDP3ChH/7wEyjZcrhao7J3koDL7kNALCtHZ
bsygiEgxfdI0gJodGqdyVdOz2lVS9AYILpNPELcCThI6MNAwyxVblDe5uMkkbV1f
m38MtTK5CIXn2q9kg7lU8w2Ml6qSbbs8JN3vrbR2DHwKKKf3Z/WOmkWemiRO0jFf
0BqMagfIYgzqRThEzfAt8MEua65eogV7Er6fpWF2EL5l3C9Zc3Ub0Cmfn3p7uk8s
Vm07RvjazyyhNHsSerIeBJ9BS+w81RqHq5RilNRy0IHJkZgd/C/CYgt2Op9GrQpr
l0oYwD0vU6g3CtC1xaswQj73vfOecywW3r3dZlemDxKL0NbdEQAZAgMBAAGjYzBh
MB0GA1UdDgQWBBTWl74jombC9qKMy6BgEMOpkrleNzAfBgNVHSMEGDAWgBTWl74j
ombC9qKMy6BgEMOpkrleNzAPBgNVHRMBAf8EBTADAQH/MA4GA1UdDwEB/wQEAwIB
BjANBgkqhkiG9w0BAQsFAAOCAQEAYbckbKeNFNg3YKooA1MgbZ3BiJPN8682Ac1c
cvBb8zoCvFQA4EukVXOhDJ5RGXgN/CfvGP0KW7Lk5qk1/erR9Tj6Us+5Gc8otUh4
KSm3JUw1Z8vjv6p4ykNXO/CV3CHOlVQ0Kds4snHvVL29KeGT9A6Krq2ZLbA+AEcH
mI0RDMhhkOWWU+FyN0w3dQvA4nNPoom+8FRvLaXCe3WO1lpiFHSk3JV2r3PO3oWa
8OhtGvY1NosqZk7WWj4Xuotj1+tv68Xu1JgGbEutMGUDla+PJqellhlE/Ah1SHAL
fX23sjEcWseLc9LJYHH3tAVRW8/8/EDzUWR2hpVBbw2S/TV3pw==
-----END CERTIFICATE-----
)pem";
```

Note that the broker IP and the MQTT password above comes from the original deployment configuration. If the project is recreated entirely, replace the configuration above as needed.

### 1. Firmware Installation and Setup
This is for first time firmware installation and VM initialization. Visit https://console.cloud.google.com/compute/instances?project=triple-pottery-516002-a0 and create a VM. Name it `air-quality-processing`. The VM should be running on Ubuntu and any machine configuration is acceptable. 

Start the VM. Open its SSH terminal, upload the project files via the upload function, then run:

```bash
cd ~/AirQuality
bash util/install.sh
```

The installer will run the controller tests, create a Python virtual environment, installs the MQTT dependency, configure the Mosquitto ACL and credentials, register `airquality.service`, and start the backend on port `8000`.

Upload the `TunnelAirQuality.ino` file to the NodeMCU controller via Arduino IDE (refer section 3).

### 2. Update an existing installation

Upload AirQuality_Threshold.zip to the VM home directory. Start the existing
service and use a separate staging folder. Keep the archive private since it
includes the original secrets.h.

```bash
cd ~
stage=$(mktemp -d)
python3 -m zipfile -e AirQuality_Threshold.zip "$stage"
bash "$stage/AirQuality/util/update.sh"
```

The script backs up the running installation and database. Flash the new ESP32
sketch from the extracted project on your computer. Both ends require M4.
Reload the dashboard after the update.

### 3. Uploading / reuploading the ESP32 firmware

1. Open `TunnelAirQuality/TunnelAirQuality.ino` in Arduino IDE.
2. Set the Wi-Fi and MQTT values in `TunnelAirQuality/secrets.h`.
3. Select the ESP32 board and COM port.
4. Compile and upload the firmware.
5. Open Serial Monitor at `115200` baud.

### 4. Starting up the project
To start up the project (complete setup), perform the following:
1. Visit https://console.cloud.google.com/compute/instances?project=triple-pottery-516002-a0 and start the VM
2. Create an SSH tunnel from Google Cloud Shell:

```bash
gcloud compute ssh air-quality-processing -- -4 -N \
  -L 127.0.0.1:8080:127.0.0.1:8000
```

Keep the command running, then open **Web Preview** on port `8080`.

3. Upload the ESP32 firmware to the NodeMCU (refer to section 3)

## Database Data Dictionary

The SQLite database (`airquality_live.db`) stores one telemetry row per accepted reading.
Each reading belongs to one ESP32 session, references one reusable decision, and can have zero or more acknowledgements.

All columns are required unless marked **nullable**.
Timestamps are Unix seconds recorded by the server. 
A missing value (`NULL`) is distinct from zero.

### AQ_Session

| Column | SQLite type | Description |
|---|---|---|
| SessionID | INTEGER | PK. Identifies one ESP32 startup. |
| DeviceBoot | TEXT | Unique 16-character hexadecimal identifier sent by the ESP32. |
| FirstReceivedAt | INTEGER | Time the server received the first accepted reading for this session, not the device boot time. |

### AQ_Telemetry

The pair `(SessionID, SequenceNo)` is unique because the device restarts its sequence after each boot.

| Column | SQLite type | Description |
|---|---|---|
| ReadingID | INTEGER | PK. Identifies a reading in server insertion order. |
| SessionID | INTEGER | FK → `AQ_Session.SessionID`. |
| SequenceNo | INTEGER | Device-assigned reading number within the session. |
| ReceivedAt | INTEGER | Time the server received the reading. |
| EntryCount | INTEGER | Cumulative vehicle entries detected by IR1 since startup. |
| ExitCount | INTEGER | Cumulative vehicle exits detected by IR2 since startup. |
| VehicleCount | INTEGER | Estimated vehicles inside: entry count minus exit count. **Nullable** only when exits exceed entries. |
| EntryBlocked | INTEGER | Entry sensor at sampling time: 0 = clear, 1 = blocked. |
| ExitBlocked | INTEGER | Exit sensor at sampling time: 0 = clear, 1 = blocked. |
| PM25 | REAL | Measured PM2.5 concentration (µg/m³). **Nullable** if unavailable. |
| Temperature | REAL | Air temperature (°C). **Nullable** if unavailable. |
| Humidity | REAL | Relative humidity (%). **Nullable** if unavailable. |
| ForecastPM25 | REAL | Predicted PM2.5 at the configured horizon (µg/m³). **Nullable** without a valid trend. |
| PMSlope | REAL | Estimated PM2.5 change per minute (µg/m³/min). **Nullable** without enough recent samples. |
| DecisionID | INTEGER | FK → `AQ_Decision.DecisionID`. |
| QualityNote | TEXT | Describes input availability, including missing humidity or an excluded vehicle count. |

### AQ_Decision

Readings share a decision when all five non-key values match.

| Column | SQLite type | Description |
|---|---|---|
| DecisionID | INTEGER | PK. Identifies a reusable controller decision. |
| AirQualityMode | TEXT | Controller classification, such as normal, preventive, moderate, severe, recovery or unavailable. |
| LEDCode | TEXT | Command code from the `outputs` table in [constants.json](./constants/constants.json). |
| FanOn | INTEGER | Automatic fan demand, 0 = off, 1 = on. |
| Reason | TEXT | Explains why the controller selected the response. |
| ActionRecommendation | TEXT | Suggested action for the person in charge. |

### AQ_Acknowledgement

The server records each matching ESP32 reply received within `telemetry.ack_seconds` of the reading.
The dashboard and CSV show only the latest reply. A reply confirms the software command, not physical operation.

| Column | SQLite type | Description |
|---|---|---|
| AcknowledgementID | INTEGER | PK. Identifies a reply in server insertion order. |
| ReadingID | INTEGER | FK → `AQ_Telemetry.ReadingID`. Identifies the reading that triggered the command. |
| LEDCode | TEXT | LED code confirmed by the ESP32, using the same codes as `AQ_Decision.LEDCode`. |
| FanOn | INTEGER | Fan state confirmed by the ESP32: 0 = off, 1 = on. |
| AcknowledgedAt | INTEGER | Time the server received the matching reply. |

## Project map

| Responsibility | Files |
|---|---|
| Configuration and validation | [constants.json](./constants/constants.json), [settings.py](./util/settings.py) |
| ESP32 firmware | [TunnelAirQuality.ino](./TunnelAirQuality/TunnelAirQuality.ino), [generate_firmware.py](./util/generate_firmware.py), generated [constants.h](./constants/constants.h) |
| Forecast and ventilation decisions | [control.py](./control.py) |
| MQTT and HTTP | [server.py](./server.py), [live.acl](./live.acl) |
| SQLite schema, legacy migration and queries | [storage.py](./storage.py) |
| Dashboard structure, styles and rendering | [index.html](./index/index.html), [style.css](./index/style.css), [script.js](./index/script.js) |
| Offline checks | [demo.py](./util/demo.py), [test_control.py](./util/test_control.py), [test_storage.py](./util/test_storage.py) |
| VM deployment and verification | [install.sh](./util/install.sh), [update.sh](./util/update.sh), [healthcheck.py](./util/healthcheck.py) |

Back up `airquality_live.db` before a manual upgrade. The server converts
legacy JSON readings to the normalized schema on first startup.
