# AirQuality – IoT-Based Preventive Ventilation System for Highway Tunnels

## 1. Problem Statement

Highway tunnels are enclosed environments with limited natural air circulation. Vehicle exhaust emissions, airborne dust and particulate matter can accumulate within these environments, particularly during periods of heavy traffic and congestion. Prolonged exposure to poor air quality poses a concern for tunnel maintenance personnel, road workers and other individuals working within these environments.

Conventional reactive ventilation systems that operate solely based on predefined air pollution thresholds have several limitations.

- **Delayed activation** – Ventilation is activated only after pollutant concentrations have reached a predefined threshold.
- **Ventilation response time** – Even after activation, ventilation requires time to circulate air and remove accumulated pollutants.
- **Lack of anticipation** – Increasing traffic density and rising pollutant concentrations may indicate an impending deterioration in air quality before a threshold is exceeded.
- **Continued exposure** – Individuals within the tunnel may remain exposed to elevated pollutant concentrations throughout the detection and ventilation process.

Alternatively, operating ventilation continuously may result in unnecessary energy consumption during periods of low traffic and acceptable air quality.

This project proposes an IoT-based preventive ventilation system that incorporates real-time air quality monitoring, vehicle occupancy estimation and short-term particulate matter forecasting. These inputs enable the system to anticipate potential deterioration in air quality and activate ventilation before pollutant concentrations exceed predefined thresholds.

The project aligns with **Sustainable Development Goal 8 (Decent Work and Economic Growth)**, particularly Target 8.8, which promotes safe and secure working environments for all workers.

## 2. Objectives

1. To develop an IoT-based monitoring system capable of collecting real-time PM2.5, temperature, humidity and vehicle occupancy data within a simulated highway tunnel environment.

2. To estimate the number of vehicles within the tunnel using infrared sensors positioned at the entrance and exit.

3. To implement a short-term PM2.5 forecasting algorithm using linear regression to anticipate changes in particulate matter concentration.

4. To develop a preventive ventilation mechanism that automatically activates ventilation based on vehicle occupancy, predicted PM2.5 concentrations and current air quality conditions.

5. To establish bidirectional communication between an ESP32 microcontroller and a Google Cloud Platform (GCP) virtual machine using MQTT.

6. To develop a web-based dashboard for remote monitoring of environmental conditions, ventilation decisions, actuator states and historical sensor readings.

## 3. Hardware Components

| Component | Quantity | Purpose |
|---|---:|---|
| ESP32 NodeMCU | 1 | Collects sensor readings, communicates with the cloud server and controls actuators. |
| HW-201 Infrared Sensor | 2 | Detects vehicles entering and exiting the tunnel. |
| PMS5003 Particulate Matter Sensor | 1 | Measures airborne PM2.5 concentration. |
| DHT11 | 1 | Measures ambient temperature and relative humidity. |
| Relay Module | 1 | Controls the electrical supply to the ventilation fan. |
| DC Fan | 1 | Represents the tunnel ventilation mechanism. |
| Green LED | 1 | Indicates normal air quality or preventive ventilation. |
| Yellow LED | 1 | Indicates moderate particulate matter concentration. |
| Red LED | 1 | Indicates severe particulate matter concentration. |

## 4. Working Principle

### 4.1 Data Acquisition

The ESP32 continuously collects environmental and traffic-related data from the connected sensors.

- The PMS5003 measures PM2.5 concentration in micrograms per cubic metre (µg/m³).
- The DHT11 measures ambient temperature (°C) and relative humidity (%).
- The first HW-201 sensor detects vehicles entering the tunnel.
- The second HW-201 sensor detects vehicles exiting the tunnel.

The ESP32 consolidates the sensor readings into a JSON packet and publishes it to the MQTT broker every five seconds.

### 4.2 Vehicle Occupancy Estimation

The approximate number of vehicles currently occupying the tunnel is calculated by subtracting the cumulative number of exiting vehicles from the cumulative number of entering vehicles.

    Vehicle Occupancy = Entrance Count - Exit Count

An increase in vehicle occupancy may indicate an increase in potential pollutant generation, particularly during traffic congestion.

The system incorporates several mechanisms to improve counting reliability.

- A 40-millisecond debounce period reduces false detections caused by unstable sensor signals.
- Each continuous obstruction is counted only once, preventing a stationary vehicle from being counted repeatedly.
- An obstruction lasting five seconds or longer causes the occupancy estimate to be flagged as uncertain.
- An exit count exceeding the entrance count also invalidates the occupancy estimate.

When vehicle occupancy becomes uncertain, the system excludes it from the ventilation decision and continues monitoring PM2.5 concentrations.

Vehicle occupancy serves as an indirect indicator of potential pollutant generation. Individual vehicle emission levels are not measured.

### 4.3 Cloud Communication

The ESP32 connects to the Internet through a Wi-Fi hotspot and communicates with an Eclipse Mosquitto MQTT broker hosted on a GCP Compute Engine virtual machine.

MQTT communication between the ESP32 and the virtual machine is secured using TLS.

| MQTT Topic | Publisher | Subscriber | Purpose |
|---|---|---|---|
| `airquality/zone1/live/telemetry` | ESP32 | Server | Transmits sensor readings and vehicle counts. |
| `airquality/zone1/live/command` | Server | ESP32 | Transmits LED and ventilation relay commands. |
| `airquality/zone1/live/state` | ESP32 | Server | Acknowledges the execution of actuator commands. |

The Python backend subscribes to the telemetry topic, processes incoming readings and determines the appropriate actuator response.

Each command is associated with a boot identifier and sequence number to prevent outdated commands from being applied to newer readings.

### 4.4 PM2.5 Prediction

The system employs simple linear regression to estimate the short-term trend of PM2.5 concentrations.

The algorithm maintains a sliding window containing up to 60 seconds of historical PM2.5 measurements.

A minimum of six valid measurements spanning at least 25 seconds is required before a prediction can be generated.

The gradient of the regression line is calculated using the following equation.

$$
\beta =
\frac{\sum_{i=1}^{n}(t_i-\bar{t})(p_i-\bar{p})}
{\sum_{i=1}^{n}(t_i-\bar{t})^2}
$$

Where

- $t_i$ represents the timestamp of a measurement.
- $p_i$ represents the corresponding PM2.5 concentration.
- $\bar{t}$ represents the mean timestamp.
- $\bar{p}$ represents the mean PM2.5 concentration.
- $\beta$ represents the estimated rate of change in PM2.5 concentration per second.

The calculated gradient is then used to forecast the PM2.5 concentration 30 seconds into the future.

$$
PM_{predicted} = \max(0, PM_{current} + 30\beta)
$$

For preventive ventilation to be triggered by the prediction, the following conditions must be satisfied.

1. The regression gradient is positive.
2. The current PM2.5 concentration exceeds the concentration recorded two measurements earlier.
3. The predicted PM2.5 concentration reaches or exceeds 50 µg/m³.
4. The current PM2.5 concentration remains below 50 µg/m³.

These conditions help reduce unnecessary activation resulting from temporary fluctuations or outdated upward trends.

#### Example

| Time (s) | PM2.5 (µg/m³) |
|---:|---:|
| 0 | 30 |
| 5 | 33 |
| 10 | 36 |
| 15 | 39 |
| 20 | 42 |
| 25 | 45 |

The estimated rate of increase is 0.6 µg/m³ per second.

$$
PM_{predicted} = 45 + (30 \times 0.6) = 63
$$

Although the current PM2.5 concentration remains below the activation threshold of 50 µg/m³, the predicted concentration exceeds it.

The system therefore activates ventilation while the current air quality classification remains normal.

### 4.5 Ventilation Control

The system incorporates both preventive and reactive ventilation mechanisms.

#### Preventive Ventilation

Ventilation is activated before the measured PM2.5 concentration reaches the moderate threshold when either of the following conditions is satisfied.

- The estimated number of vehicles within the tunnel reaches five or more.
- The rising PM2.5 trend predicts a concentration of at least 50 µg/m³ within the next 30 seconds.

#### Reactive Ventilation

Ventilation is activated whenever the measured PM2.5 concentration reaches or exceeds 50 µg/m³, regardless of the vehicle occupancy estimate or predicted concentration.

This provides a response mechanism for unexpected pollution events that cannot be anticipated by the forecasting algorithm.

#### Actuator Decision Table

| PM2.5 (µg/m³) | Condition | LED State | Fan State |
|---|---|---|---|
| < 50 | Normal air quality | Green | OFF |
| < 50 | High vehicle occupancy | Green blinking | ON |
| < 50 | Predicted deterioration | Green blinking | ON |
| < 50 | Recovery period | Green blinking | ON |
| 50–150 | Moderate particulate matter concentration | Yellow | ON |
| > 150 | Severe particulate matter concentration | Red | ON |
| Unavailable | Missing or invalid PM2.5 readings | OFF | OFF |

Relative humidity exceeding 80% provides additional environmental context during moderate PM2.5 conditions. Temperature and humidity readings are also displayed on the dashboard.

The ventilation fan is controlled through an active-LOW mechanical relay connected to GPIO21.

| GPIO21 Output | Relay State | Fan State |
|---|---|---|
| HIGH | De-energised | OFF |
| LOW | Energised | ON |

The `fanspeed` variable represents the calculated ventilation demand. The physical relay supports binary ON/OFF switching and does not provide variable-speed PWM control.

### 4.6 Ventilation Recovery

Immediately deactivating ventilation when PM2.5 falls below the activation threshold may result in frequent switching when readings fluctuate around the threshold.

To reduce unnecessary relay switching, the system implements hysteresis and a recovery period.

Ventilation is deactivated when all applicable conditions are satisfied.

- PM2.5 concentration falls to 40 µg/m³ or below.
- Vehicle occupancy falls to three vehicles or fewer, provided the occupancy estimate is reliable.
- No preventive ventilation trigger remains active.
- Recovery conditions are maintained continuously for 20 seconds.

The difference between activation and deactivation thresholds helps maintain stable ventilation behaviour.

| Parameter | Activation | Deactivation |
|---|---:|---:|
| PM2.5 concentration | ≥ 50 µg/m³ | ≤ 40 µg/m³ |
| Vehicle occupancy | ≥ 5 | ≤ 3 |
| Recovery duration | Immediate | 20 seconds |

### 4.7 Actuator Execution and Acknowledgement

Upon receiving a valid MQTT command, the ESP32 updates the corresponding LED and relay outputs.

An acknowledgement is subsequently published to the MQTT state topic, allowing the backend to determine whether the requested GPIO outputs have been applied.

If the ESP32 fails to receive a valid command within 15 seconds, the actuator outputs are deactivated.

The acknowledgement confirms software-level GPIO execution. Physical fan rotation cannot be independently verified without an additional feedback sensor.

### 4.8 Dashboard and Data Storage

The web-based dashboard provides a centralised interface for monitoring the tunnel environment and ventilation system.

The dashboard displays the following information.

- Current PM2.5 concentration
- Predicted PM2.5 concentration
- PM2.5 rate of change
- Ambient temperature and relative humidity
- Vehicle entrance and exit counts
- Estimated vehicle occupancy
- Current air quality classification
- Calculated ventilation demand
- Requested relay state
- Acknowledged actuator state
- Historical PM2.5 measurements
- Ventilation decisions and recommended actions

Sensor readings, predictions, ventilation decisions and actuator acknowledgements are stored in an SQLite database.

Historical records can be exported in CSV format for further analysis.

The dashboard also provides an isolated scenario testing interface that allows users to evaluate individual environmental conditions without affecting the physical actuators or live prediction history.

## 5. Software Components

| Technology | Purpose |
|---|---|
| Arduino C++ | ESP32 firmware and hardware interaction. |
| Python | Backend processing, prediction and ventilation control. |
| Eclipse Mosquitto | MQTT message broker. |
| Paho MQTT | Python MQTT client for the backend. |
| PubSubClient | MQTT client for the ESP32. |
| SQLite | Persistent storage of sensor readings and ventilation decisions. |
| HTML | Dashboard structure. |
| CSS | Dashboard styling and layout. |
| JavaScript | Dynamic dashboard updates and data visualisation. |
| Google Cloud Platform | Hosting of the MQTT broker, backend and dashboard. |
| systemd | Management and automatic startup of the backend service. |

## 6. Project Files

### Arduino

| File | Description |
|---|---|
| `Arduino/TunnelAirQuality.ino` | Main ESP32 firmware. Handles sensor acquisition, vehicle counting, Wi-Fi connectivity, MQTT communication, LED control, relay activation and actuator acknowledgements. |
| `Arduino/secrets.h` | Stores Wi-Fi credentials, MQTT connection details, authentication credentials and the TLS certificate authority. This file should remain private and be excluded from version control. |

### Backend

| File | Description |
|---|---|
| `server.py` | Main backend application. Receives MQTT telemetry, invokes the ventilation controller, stores readings, publishes actuator commands and serves the dashboard and HTTP API. |
| `control.py` | Contains the air quality classification rules, linear regression algorithm, PM2.5 forecasting, preventive ventilation logic and recovery mechanism. |
| `demo.py` | Performs offline tests to verify classification thresholds, prediction calculations, relay activation and recovery behaviour without operating physical hardware. |

### Frontend

| File | Description |
|---|---|
| `index/index.html` | Defines the dashboard structure, monitoring cards, scenario testing form, historical graph and decision table. |
| `index/style.css` | Defines the visual appearance, colours, typography and responsive layout of the dashboard. |
| `index/script.js` | Retrieves readings from the backend, updates dashboard components, renders historical measurements and processes scenario testing requests. |

### Deployment and Documentation

| File | Description |
|---|---|
| `update.sh` | Updates an existing backend deployment on the virtual machine. Creates backups, runs verification tests, replaces application files and restarts the systemd service. |
| `README.md` | Documents the problem statement, objectives, system architecture, working principle and project files. |

### Runtime Files

The following files are generated or configured on the virtual machine during deployment and operation.

| File | Description |
|---|---|
| `airquality_live.db` | SQLite database containing historical measurements, predictions, ventilation decisions and actuator acknowledgements. |
| `.mqtt.env` | Stores the MQTT backend authentication password. |
| `airquality.service` | systemd service configuration responsible for running the Python backend automatically. |

## 7. System Limitations

- The HW-201 sensors estimate vehicle occupancy but cannot distinguish vehicle types or determine individual emission levels.
- Infrared detection accuracy may be affected by object colour, surface reflectivity, sensor alignment and closely spaced vehicles.
- The linear regression algorithm assumes that recent PM2.5 trends continue over a short prediction horizon. Sudden environmental changes may reduce prediction accuracy.
- The system monitors particulate matter and cannot independently identify hazardous gases, fires or the source of airborne particles.
- The mechanical relay supports binary fan activation. Variable-speed ventilation would require a suitable motor controller.
- Physical fan rotation cannot be confirmed through GPIO acknowledgement alone.
- The ventilation control mechanism depends on network connectivity and the availability of the cloud server.
- The classification thresholds, vehicle occupancy limits and recovery durations are configurable parameters selected for prototype demonstration.

This project is a scaled-down IoT prototype intended to demonstrate the feasibility of preventive ventilation. Its thresholds and control mechanisms have not been validated for deployment in operational highway tunnels or safety-critical environments.

## 8. How to Run the System

### 8.1 Start the Cloud Server

1. Log in to Google Cloud Console.
2. Navigate to **Compute Engine → VM Instances**.
3. Start the `air-quality-processing` virtual machine.
4. Verify that the external IP address matches the MQTT broker address configured in `secrets.h`.

### 8.2 Deploy the Application

Open the virtual machine's SSH terminal and upload `AirQuality.zip` using the **Upload File** button.

Execute the following commands to update the existing application installation.

```bash
cd ~
stage=$(mktemp -d)
python3 -m zipfile -e 'AirQuality.zip' "$stage"
bash "$stage/AirQuality/update.sh"
```

The update script automatically performs the following operations.

- Executes the application tests.
- Backs up existing application files.
- Updates the backend and dashboard files.
- Restarts the application service.
- Verifies that the dashboard is accessible on port 8000.

Upon successful execution, the following message should appear.

```text
AirQuality update verified on port 8000.
```

This step is only required when deploying an updated version of the application. An existing installation with an active application service is required.

### 8.3 Configure and Start the ESP32

1. Activate the mobile hotspot.
2. Open `TunnelAirQuality.ino` using Arduino IDE.
3. Verify the Wi-Fi credentials, MQTT credentials and broker address in `secrets.h`.
4. Select the appropriate ESP32 board and COM port.
5. Compile and upload the firmware.
6. Ensure both infrared sensors are unobstructed during initialisation.
7. Open Serial Monitor at a baud rate of `115200` to observe sensor readings and communication status.

Allow approximately 30 seconds for the particulate matter sensor to warm up.

The firmware only needs to be uploaded again when its source code or configuration changes.

### 8.4 Access the Monitoring Dashboard

Open **Google Cloud Shell** and execute the following command to establish SSH port forwarding between Cloud Shell and the virtual machine.

```bash
gcloud compute ssh air-quality-processing -- -4 -N \
-L 127.0.0.1:8080:127.0.0.1:8000
```

Keep the Cloud Shell terminal running throughout the monitoring session.

1. Select **Web Preview**.
2. Select **Preview on port 8080**.
3. Wait for the dashboard to display live sensor readings.

The dashboard provides real-time environmental measurements, vehicle occupancy, predicted PM2.5 concentrations, ventilation decisions and actuator acknowledgements.

### 8.5 Subsequent Startups

Once the application and firmware have been successfully deployed, subsequent startups only require the following steps.

1. Start the GCP virtual machine.
2. Verify the MQTT broker address.
3. Activate the mobile hotspot.
4. Power on the ESP32.
5. Establish SSH port forwarding using the command in Section 5.4.
6. Open the monitoring dashboard through Web Preview.

The Mosquitto MQTT broker and AirQuality application service should start automatically when the virtual machine starts, provided both services are enabled.

### 8.6 System Shutdown

1. Disconnect the ESP32 and fan power supply.
2. Press `Ctrl+C` in Google Cloud Shell to terminate SSH port forwarding.
3. Stop the virtual machine through Google Cloud Console.
4. Disable the mobile hotspot.