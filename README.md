# CPC357 Project - Group Q

The ESP32 sends sensor readings over MQTT. The Python controller running in the cloud
chooses one output, the server records it in SQLite and publishes the command, and the
ESP32 acknowledges the output write. The dashboard shows both the command
and the latest matching acknowledgement, not measured fan rotation.

## Configuration

Each runtime has its own editable constants file.

| Runtime | File | Apply changes |
|---|---|---|
| Python | [BackendConstants.py](constants/BackendConstants.py) | Restart the backend |
| ESP32 | [FirmwareConstants.h](constants/FirmwareConstants.h) | Compile and upload the sketch |
| Browser | [DashboardConstants.js](constants/DashboardConstants.js) | Reload the dashboard |

Keep the dashboard settings as a JSON-compatible JavaScript object and firmware
constants as literal declarations, one per line. From the project root run
`python3 -m util.checks pre` before deploying. It checks shared settings and
controller behaviour. The installer runs it automatically, then runs
`python3 -m util.checks post` after startup to verify the local API and JS file.
The checks compare files in the archive. They cannot inspect the flashed ESP32
or the broker's active permissions. If the prefix changes, update live.acl and
the installed Mosquitto ACL. Keep credentials in local secrets.h and .mqtt.env.

### Ventilation rules

The controller fits an exponentially weighted line to the last 60 seconds of
PM2.5 history. It requires at least six readings spanning 25 seconds. The
weight of each reading is 2 raised to the power of (−age in seconds / 2.5).
The latest reading has weight 1. At 3, 6 and 12 seconds old the relative
weights are about 0.435, 0.189 and 0.036. PM_HALF_LIFE_SECONDS in control.py
controls this response. This is a prototype setting chosen using simulated
scenarios. A shorter half-life increases sensitivity to noise.

The forecast starts at the latest reading and projects the slope 30 seconds
ahead. The controller limits the slope to the direction and magnitude of
the latest interval. Equal consecutive readings give a flat projection.
A nonmonotonic four-sample wobble spanning at most 2 µg/m³ also gives a flat
projection. The dashboard reports this final slope per minute. A steep
decline can project to the zero floor while measured pollution remains high.
Only measured PM2.5 can start recovery. A rising forecast can still increase
fan demand. Missing readings and gaps over 12 seconds restart trend warm-up.

The highest applicable demand wins. These are configurable tabletop demo values.

| Input | Automatic fan demand |
|---|---|
| Current PM2.5 or rising forecast from 50 through 150 µg/m³ | 70% |
| Current PM2.5 or rising forecast above 150 µg/m³ | 100% |
| 3–4, 5–7, or at least 8 vehicles | 40%, 70%, or 100% respectively |
| Temperature ≥34°C or ≥38°C | 40% or 70% respectively |
| After measured PM2.5 reaches ≥50 µg/m³ | Minimum 40% until measured PM2.5 stays strictly below 50 µg/m³ for 20 seconds |
| Missing PM | Off, lamps off, trend reset, including in manual mode |

The prototype estimates tunnel occupancy from cumulative entries minus exits.
It uses this count as a proxy for congestion. A more detailed model could combine
entry and exit rates (vehicles per minute) with speed or travel time to distinguish
slow queues from busy, free-flowing traffic. The demo uses occupancy alone so
the audience can reproduce each threshold with a few vehicle passes.

Forecast, traffic and temperature demands drop as soon as their conditions clear.
They cannot trigger recovery or interrupt the measured PM2.5 timer. Missing PM
or a sampling gap over 12 seconds restarts the timer if recovery is pending.
The first measured value below 50 starts the timer, including values from 41 to 49.
A reading of 50 or higher resets the timer. The next sample at or after 20 seconds
ends recovery. At three-second intervals this normally takes 21 seconds.
The dashboard shows elapsed time in the decision reason. The 40% value refers to fan duty.
A new ESP32 session resets the controller.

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

The backend accepts only 0, 102, 179 or 255 and null for Auto. A missing PM
measurement forces X/0 with issuer AUTO even if a manual setting is selected.
The API keeps recent automatic recommendations and matching acknowledgements
in memory. The CSV contains persistent history only.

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

The dashboard loads /DashboardConstants.js before /script.js. The /api endpoint
returns the newest readings first. /recent.csv exports oldest first.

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
cd ~
python3 -m zipfile -e AirQuality.zip .
cd ~/AirQuality
bash util/install.sh
```

The installer runs offline checks, installs Paho MQTT into a virtual environment,
creates and validates airquality_utc.db, then configures and starts airquality.service.
The VM needs an existing Mosquitto setup for live data. Supply its backend password
when prompted. Keep secrets.h locally for Arduino builds.

### 2. Reinstalling from a ZIP

Upload the new archive and repeat the commands in section 1. Reload the dashboard
after the service restarts. Extract into an empty project directory for a clean
development install. Extracting over an existing folder leaves extra files there.
The installer creates the SQLite tables and populates the lookups on first use.
A normal service restart keeps recorded measurements.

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

## Database data dictionary

SQLite stores one row per accepted measurement in `airquality_utc.db`.
Run `python3 -m storage` from the project root to initialise or verify it.

### AQ_Telemetry

| Column | SQLite type | Meaning |
|---|---|---|
| ReceivedAt | TEXT PK | Server receipt time in UTC, e.g. 2027-01-01T03:30:03.482197Z. Ties advance by one microsecond until unique. |
| VehicleCount | INTEGER | Entries minus exits, NULL when negative. |
| PM25 | REAL | Particulate concentration in µg/m³. |
| Temperature | REAL | Air temperature in °C. |
| Humidity | REAL | Relative humidity in percent. |
| ForecastPM25 | REAL | Forecast in µg/m³ at the configured horizon. |
| PMSlope | REAL | PM2.5 trend in µg/m³/min. |
| AssessmentID | INTEGER FK | References AQ_Assessment. |
| AssessmentEvidence | TEXT | Explanation produced for this reading. |
| DecisionID | INTEGER FK | References AQ_Decision for the selected actuator command. |
| PWMIssuer | TEXT | AUTO or MANUAL according to the applied PWM source. |

Sensor measurements and trend values are NULL when unavailable. The dashboard
displays local time. CSV uses the UTC key and expands both lookup references.
The CSV fields mode, reason and issuer correspond to AirQualityAssessment,
AssessmentEvidence and PWMIssuer.

### AQ_Assessment

AssessmentID (INTEGER primary key) identifies one unique AirQualityAssessment
(TEXT). The 14 entries match the controller labels in BackendConstants.ASSESSMENTS.

### AQ_Decision

DecisionID (INTEGER primary key) identifies a unique pair of LEDCode (TEXT)
and PWMValue (INTEGER). ID 1 is X/0. IDs 2–25 cover G, g, Y, y, R, r in that
order, each with PWM 0, 102, 179 and 255. Lowercase indicates blinking.
Keep IDs stable when changing lookups. The issuer belongs to each reading.

### Runtime state

Boot and sequence tracking, entry and exit counters, IR status, quality notes,
operator advice, automatic PWM, manual selection and acknowledgements reset on
backend restart. Recent live details are held for the dashboard history window.
An acknowledgement confirms a software command only. The HTTP API checks the
four supported PWM levels. Firmware still parses the original 8-bit protocol.

## Project map

| Responsibility | Files |
|---|---|
| Configuration | See the three runtime files above |
| ESP32 firmware | [TunnelAirQuality.ino](./TunnelAirQuality/TunnelAirQuality.ino) |
| Forecast and ventilation decisions | [control.py](./control.py) |
| MQTT and HTTP | [server.py](./server.py), [live.acl](./live.acl) |
| SQLite schema, lookup seeding and queries | [storage.py](./storage.py) |
| Dashboard structure, styles and rendering | [index.html](./index/index.html), [style.css](./index/style.css), [script.js](./index/script.js) |
| Deployment and checks | [install.sh](./util/install.sh), [checks.py](./util/checks.py) |
