"""Receive the ESP32 readings, save the ventilation decision and update the dashboard.

Each live reading goes through Controller.step() in control.py. The dashboard
can also call classify() through /preview to try a single set of readings
without changing the PM2.5 history or the LEDs.
"""


import os, json, sqlite3, threading, time, re, logging, csv, io
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
import paho.mqtt.client as mqtt
from control import Controller, MODERATE_LIMIT, SEVERE_LIMIT, classify
from urllib.parse import urlsplit, parse_qs

# MQTT topics used by the ESP32 and the server
# Topic     | Sender | Contents
# ----------|--------|--------------------------------------------
# telemetry | ESP32  | Sensor readings and vehicle counts
# command   | Server | LED and relay selected for this reading
# state     | ESP32  | Acknowledgement of the LED and relay command
base = "airquality/zone1/live/"  # Add the topic name after the last slash.

# The dashboard may request readings while the ESP32 is sending a new one.
# Allow one thread at a time to use the shared database connection.
lock = threading.Lock()

# Both the MQTT client and the HTTP server use this SQLite database.
db = sqlite3.connect("airquality_live.db", check_same_thread=False)

# One row per reading in pm_log
# - id gives the order in which the server saved the readings.
# - boot identifies the ESP32 startup. seq counts readings since that startup.
# - ts is the time the server received the reading in Unix seconds.
# - body contains the measurements, forecast and ventilation decision as JSON.
# - ack stays NULL until the ESP32 acknowledges the matching LED and relay command.
db.execute(
    "CREATE TABLE IF NOT EXISTS pm_log(id INTEGER PRIMARY KEY, boot TEXT, seq INTEGER, ts INTEGER, body TEXT, ack TEXT, UNIQUE(boot,seq))"
)

# Keep the last minute of PM2.5 readings for the 30-second forecast.
engine = Controller()

# Remember which ESP32 startup the readings belong to.
session = None

def connect(client, userdata, flags, reason_code, properties):
    """Subscribe to the ESP32 readings and LED acknowledgements each time we connect.

    - client is the MQTT client connected to Mosquitto on the VM.
    - reason_code tells us whether Mosquitto accepted the connection.
    - userdata, flags and properties are supplied by Paho and unused here.
    """
    if reason_code.is_failure:
        logging.error("MQTT %s", reason_code)
        return
    # Subscribe again after a reconnect. The 0 requests QoS 0 for each topic.
    client.subscribe([(base + "telemetry", 0), (base + "state", 0)])
    print("Live MQTT connected", flush=True)


def receive(client, userdata, message):
    """Process one sensor reading or LED acknowledgement from the ESP32.

    - client publishes the LED and relay command once the reading has been saved.
    - userdata is optional user data supplied by Paho and is unused here.
    - message.topic tells us whether the ESP32 sent a reading or a reply.
    - message.payload contains the corresponding JSON packet.
    """
    global session, engine
    # Ignore retained messages from an earlier connection and packets over 768 bytes.
    if message.retain or len(message.payload) > 768:
        return
    try:
        # Decoded JSON from either the telemetry or acknowledgement topic.
        packet = json.loads(message.payload)
        if not isinstance(packet, dict):
            return
        # Both the firmware and the server use version 3 of the message format.
        if packet.get("matrix") != 3:
            return
        # The sequence number starts over when the ESP32 restarts.
        # Use both boot and seq to identify the reading the LED and relay command belongs to.
        # boot contains 16 hexadecimal characters. seq is a positive 32-bit integer.
        boot, seq = packet["boot"], packet["seq"]
        if (
            not re.fullmatch("[0-9a-f]{16}", boot)
            or type(seq) != int
            or not 0 < seq <= 4294967295
        ):
            return
        # VM receipt time in Unix seconds for freshness checks and display.
        now = int(time.time())
        with lock, db:
            if message.topic == base + "state":
                # The ESP32 has 12 seconds from when we received the reading to reply.
                stored_decision = db.execute(
                    "SELECT body FROM pm_log WHERE boot=? AND seq=? AND ts>=?",
                    (boot, seq, now - 12),
                ).fetchone()
                if stored_decision:
                    # Compare the returned LED code with the one selected by control.py.
                    # A matching reply confirms the command in software. It cannot verify the lamp.
                    result = json.loads(stored_decision[0])
                    if (packet["led"] == result["led"]
                            and type(packet.get("fan")) is bool
                            and packet["fan"] is result.get("fan")):
                        db.execute(
                            "UPDATE pm_log SET ack=? WHERE boot=? AND seq=?",
                            (json.dumps(dict(led=packet["led"], fan=packet["fan"], at=now)), boot, seq),
                        )
                return
            if message.topic != base + "telemetry":
                return
            # Check the integer fields before calculating the vehicle count.
            # - in and out are the cumulative counts from IR1 and IR2.
            # - epoch is the time the ESP32 took the reading in Unix seconds.
            # - entry_blocked and exit_blocked describe the two IR sensors.
            # - uncertain indicates that the ESP32 cannot confirm the count.
            for key in (
                "in",
                "out",
                "epoch",
                "entry_blocked",
                "exit_blocked",
                "uncertain",
            ):
                if type(packet[key]) != int or not 0 <= packet[key] < 2**32:
                    return
            # Allow up to 10 seconds difference between the ESP32 timestamp and VM time.
            if abs(now - packet["epoch"]) > 10:
                return
            # A sensor can report null if it fails. Reject values outside the ranges below.
            # Both the minimum and maximum are accepted.
            for key, minimum, maximum in [
                ("temperature", 0, 50),
                ("humidity", 0, 100),
                ("pm25", 0, 65535),
            ]:
                # The current measurement in °C, percent or µg/m³.
                value = packet[key]
                if value is not None and (
                    type(value) not in (float, int) or not minimum <= value <= maximum
                ):
                    return
            # Most recent sequence number for this boot. Ignore repeats and older arrivals.
            last_sample = db.execute(
                "SELECT seq FROM pm_log WHERE boot=? ORDER BY seq DESC LIMIT 1", (boot,)
            ).fetchone()
            if last_sample and seq <= last_sample[0]:
                return
            if boot != session:
                # The ESP32 has restarted. Keep earlier readings in SQLite,
                session = boot
                # but start a new trend so the forecast only uses readings from this boot.
                engine = Controller()
            # Assume the one-way tunnel was empty when counting started.
            # cars = IR1_count (entry) - IR2_count (exit)
            cars = packet["in"] - packet["out"]
            # More exits than entries would give a negative vehicle count.
            # Exclude an unreliable count from the demand calculation and still use PM2.5.
            count_uncertain = bool(packet["uncertain"] or cars < 0)
            # Use the time the ESP32 took the reading to calculate the PM2.5 trend.
            # result includes the 30-second forecast, calculated demand, relay request and LED code.
            result = engine.step(
                packet["epoch"],
                packet["pm25"],
                cars,
                count_uncertain,
                packet["humidity"],
            )
            # Copy each sensor field into a new database record and add the decision below.
            row = {
                field: packet[field]
                for field in (
                    "in",
                    "out",
                    "pm25",
                    "temperature",
                    "humidity",
                    "entry_blocked",
                    "exit_blocked",
                )
            }
            # Show an uncertain count as unavailable. Zero would imply an empty tunnel.
            row.update(result, ts=now, cars=None if count_uncertain else cars)
            db.execute(
                "INSERT INTO pm_log VALUES(NULL,?,?,?,?,NULL)",
                (boot, seq, now, json.dumps(row)),
            )
        # Command format: boot:seq:M3:led:fan. The ESP32 uses boot and seq to reply.
        # Send the relay state as 0 or 1. fanspeed stays on the dashboard.
        client.publish(base + "command", f"{boot}:{seq}:M3:{result['led']}:{int(result['fan'])}")
    except (ValueError, TypeError, KeyError, OverflowError):
        logging.warning("Malformed packet skipped")


def records(limit):
    """Read the latest measurements and their LED acknowledgements, newest first.

    - limit is the maximum number of readings requested by the dashboard or CSV export.
    """
    with lock:
        # body_json holds the saved reading and decision. Leave ack as None
        # if the ESP32 has yet to confirm the LED and relay command in ack_json.
        return [
            dict(json.loads(body_json), ack=json.loads(ack_json) if ack_json else None)
            for body_json, ack_json in db.execute(
                "SELECT body,ack FROM pm_log ORDER BY id DESC LIMIT ?", (limit,)
            )
        ]


class Handler(BaseHTTPRequestHandler):
    """Handle requests from the dashboard while MQTT runs in the background."""

    def do_GET(self):
        """Choose what to send to the browser based on the requested path.

        Path        | Response
        ------------|----------------------------------------------------
        /           | Dashboard page
        /api        | Latest 120 readings and the two PM2.5 thresholds
        /preview    | Classification for one set of user inputs
        /recent.csv | Up to 17,280 readings in chronological order
        """
        # Use the route alone here. Only the preview needs query parameters.
        path = self.path.split("?")[0]
        # data holds the response in bytes. content_type tells the browser how to read it.
        if path == "/api":
            # At five seconds per reading, 120 readings cover about ten minutes.
            # limit and high are the moderate and severe PM2.5 thresholds in control.py.
            data = json.dumps(
                dict(protocol=3, broker=bool(os.environ.get("MQTT_PASSWORD")) and client.is_connected(),
                     now=int(time.time()), rows=records(120), limit=MODERATE_LIMIT, high=SEVERE_LIMIT)
            ).encode()
            content_type = "application/json"
        elif path == "/preview":
            # Preview one reading without adding it to the live trend or sending a command.
            try:
                # Each query parameter has a list of values. Take the first value for each field.
                query = parse_qs(urlsplit(self.path).query)
                # pm is PM2.5 in µg/m³, rh is relative humidity (%) and cars is occupancy.
                pm, rh, cars = (int(query[field][0]) for field in ("pm", "rh", "cars"))
                if not (0 <= pm <= 65535 and 0 <= rh <= 100 and 0 <= cars <= 1000):
                    raise ValueError()
                data = json.dumps(classify(pm, rh, cars)).encode()
                content_type = "application/json"
            except (ValueError, KeyError, IndexError):
                # A missing, non-integer or out-of-range input makes the preview invalid.
                return self.send_error(400)
        elif path == "/recent.csv":
            # At a five-second interval, 17,280 rows cover one day.
            rows = records(17280)
            # Build the CSV in memory without creating a temporary file.
            csv_buffer = io.StringIO()
            if rows:
                # Keep the first sample's column order and include fields from earlier firmware.
                fields = list(dict.fromkeys(key for row in rows for key in row))
                writer = csv.DictWriter(csv_buffer, fieldnames=fields)
                writer.writeheader()
                # Export one recorded row at a time, oldest first.
                for row in reversed(rows):
                    # Keep the LED code and acknowledgement time together in one CSV field.
                    row["ack"] = json.dumps(row["ack"])
                    writer.writerow(row)
            data = csv_buffer.getvalue().encode()
            content_type = "text/csv"
        elif path in ("/", "/style.css", "/script.js"):
            # Only these files are public. Never expose credentials or the database.
            filename, content_type = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/style.css": ("style.css", "text/css; charset=utf-8"),
                "/script.js": ("script.js", "text/javascript; charset=utf-8"),
            }[path]
            data = (Path(__file__).parent / "index" / filename).read_bytes()
        else:
            return self.send_error(404)
        # Send the number of bytes in this response and ask the browser to fetch
        # fresh data the next time it requests the same path.
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        """Skip the default HTTP log entry each time the dashboard polls the server.

        - args contains the message format and values supplied by the HTTP server.
        """


if __name__ == "__main__":
    # Without MQTT_PASSWORD the dashboard can still show saved readings and
    # run the preview. No new readings or LED and relay commands pass through this server.
    if os.environ.get("MQTT_PASSWORD"):
        # The Python MQTT client runs on the VM alongside Mosquitto.
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id="preventive-cloud"
        )
        # Use the backend account for the VM. The ESP32 has its own MQTT account.
        client.username_pw_set("backend", os.environ["MQTT_PASSWORD"])
        client.on_connect = connect
        client.on_message = receive
        # Connect to the local broker with a 30-second keepalive. Run the MQTT
        # loop in a separate thread so the dashboard can serve requests at the same time.
        client.connect_async("127.0.0.1", 1883, 30)
        client.loop_start()
    # Cloud Shell forwards port 8080 to port 8000 on the VM through SSH.
    ThreadingHTTPServer(("127.0.0.1", 8000), Handler).serve_forever()
