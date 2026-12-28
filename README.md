# CPC357 Project - Group Q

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

Note that the broker IP and the MQTT password above comes from the configuration prepared for the demonstration. If the project is recreated entirely, replace the configuration above as needed.

### 1. Firmware Installation and Setup
This is for first time firmware installation and VM initialization. Visit https://console.cloud.google.com/compute/instances?project=triple-pottery-516002-a0 and create a VM. Name it `air-quality-processing`. The VM should be running on Ubuntu and any machine configuration is acceptable. 

Start the VM. Open its SSH terminal, upload the project files via the upload function, then run:

```bash
cd ~/AirQuality
bash install.sh
```

The installer will run the demo tests, create a Python virtual environment, installs the MQTT dependency, configure the Mosquitto ACL and credentials, register `airquality.service`, and start the backend on port `8000`.

Upload the `TunnelAirQuality.ino` file to the NodeMCU controller via Arduino IDE (refer section 3).

### 2. Firmware update
If the firmware has been setup previously, but needs to be updated, do the following:
1. Start the `air-quality-processing` VM and open its SSH terminal.
2. Run
```bash
rm AirQuality.zip
```
to remove the old installation.
3. Upload the new firmware and run:

```bash
cd ~
stage=$(mktemp -d)
python3 -m zipfile -e 'AirQuality.zip' "$stage"
bash "$stage/AirQuality/update.sh"
```

The update script tests the application, backs up the existing files, replaces the backend and dashboard files, restarts the service, and verifies port `8000`.

4. Reupload the `TunnelAirQuality.ino` file to the NodeMCU if needed (refer section 3).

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
| VehicleCount | INTEGER | Estimated vehicles inside: entry count minus exit count. **Nullable** if the count is unreliable or negative. |
| EntryBlocked | INTEGER | Entry sensor at sampling time: 0 = clear, 1 = blocked. |
| ExitBlocked | INTEGER | Exit sensor at sampling time: 0 = clear, 1 = blocked. |
| PM25 | REAL | Measured PM2.5 concentration (µg/m³). **Nullable** if unavailable. |
| Temperature | REAL | Air temperature (°C). **Nullable** if unavailable. |
| Humidity | REAL | Relative humidity (%). **Nullable** if unavailable. |
| ForecastPM25 | REAL | Predicted PM2.5 concentration 30 seconds ahead (µg/m³). **Nullable** without a valid trend. |
| PMSlope | REAL | Estimated PM2.5 change per minute (µg/m³/min). **Nullable** without enough recent samples. |
| DecisionID | INTEGER | FK → `AQ_Decision.DecisionID`. |
| FanSpeed | INTEGER | Calculated ventilation demand (%), not measured fan speed. **Nullable** when PM2.5 is unavailable. |
| QualityNote | TEXT | Describes input availability, including missing humidity or an excluded vehicle count. |

### AQ_Decision

Readings share a decision when all five non-key values match. The relay command is separate from the demand percentage.

| Column | SQLite type | Description |
|---|---|---|
| DecisionID | INTEGER | PK. Identifies a reusable controller decision. |
| AirQualityMode | TEXT | Controller classification, such as normal, preventive, moderate, severe, recovery or unavailable. |
| LEDCode | TEXT | Commanded LED: `G` = green, `g` = blinking green, `Y` = yellow, `R` = red, `X` = off. |
| FanOn | INTEGER | Commanded relay state: 0 = off, 1 = on. |
| Reason | TEXT | Explains why the controller selected the response. |
| ActionRecommendation | TEXT | Suggested action for the person in charge. |

### AQ_Acknowledgement

The server records each matching ESP32 reply received within 12 seconds of the reading.
The dashboard and CSV show only the latest reply. A reply confirms the software command, not physical operation.

| Column | SQLite type | Description |
|---|---|---|
| AcknowledgementID | INTEGER | PK. Identifies a reply in server insertion order. |
| ReadingID | INTEGER | FK → `AQ_Telemetry.ReadingID`. Identifies the reading that triggered the command. |
| LEDCode | TEXT | LED code confirmed by the ESP32, using the same codes as `AQ_Decision.LEDCode`. |
| FanOn | INTEGER | Relay state confirmed by the ESP32: 0 = off, 1 = on. |
| AcknowledgedAt | INTEGER | Time the server received the matching reply. |

## File Logic

- **`TunnelAirQuality/TunnelAirQuality.ino`** — ESP32 firmware that reads the air-quality and traffic sensors, counts incoming and outgoing vehicles, connects to Wi-Fi and MQTT, and applies actuator commands from the backend.

- **`TunnelAirQuality/secrets.h`** — Stores the Wi-Fi credentials, MQTT broker address, authentication credentials, and TLS certificate used for secure ESP32-to-server communication.

- **`control.py`** — Implements air-quality classification, linear-regression prediction of PM2.5 30 seconds ahead, preventive and reactive ventilation decisions, LED behaviour, and recovery/hysteresis logic.

- **`storage.py`** — Creates the SQLite tables and converts legacy JSON readings on first startup. Each `AQ_Telemetry` row references an `AQ_Session` (ESP32 boot) and a reusable `AQ_Decision`. All matching replies go into `AQ_Acknowledgement`; the dashboard and CSV show only the latest per reading. Back up `airquality_live.db` before a manual upgrade. Deploy both `server.py` and `storage.py` together.

- **`server.py`** — Runs the cloud backend. It receives and validates MQTT telemetry, calculates vehicle occupancy, calls the ventilation controller, stores historical data in SQLite, sends actuator commands to the ESP32, and serves the dashboard and HTTP API.

- **`index/index.html`** — Defines the dashboard structure, including live sensor values, vehicle occupancy, ventilation status, historical charts, and scenario evaluation controls.

- **`index/style.css`** — Defines the dashboard colours, typography, component layout, and responsive styling.

- **`index/script.js`** — Retrieves data from the backend, updates live dashboard values, renders charts, and handles scenario evaluation.

- **`demo.py`** — Runs predefined tests for PM2.5 classification, prediction behaviour, ventilation decisions, relay activation, and recovery logic without physical sensors.

- **`live.acl`** — Defines MQTT publish and subscribe permissions for the ESP32 and backend on each MQTT topic.

- **`install.sh`** — Performs the initial VM deployment: installs dependencies, configures MQTT access, creates the systemd service, starts the backend, and checks dashboard readiness.

- **`update.sh`** — Updates an existing deployment by testing the code, backing up current files, replacing application files, restarting the backend service, and verifying the dashboard.
