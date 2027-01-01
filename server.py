"""MQTT callbacks and HTTP endpoints for the tunnel monitor."""

import csv
import io
import json
import logging
import os
import re
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import paho.mqtt.client as mqtt

import storage
from control import Controller
from util.settings import DASHBOARD, PUBLIC_SETTINGS, SENSORS, SERVER, TELEMETRY

base = TELEMETRY["topic_prefix"]
PROTOCOL = TELEMETRY["protocol"]
client = None
lock = threading.Lock()
db = sqlite3.connect("airquality_live.db", check_same_thread=False)
storage.initialize(db)
engine = Controller()
session = None
manual_pwm = None  # Shared by dashboards until Auto or a service restart.


def connect(client, userdata, flags, reason_code, properties):
    # Subscribe to telemetry and command acknowledgement topics.
    if reason_code.is_failure:
        logging.error("MQTT %s", reason_code)
        return
    client.subscribe([(base + "telemetry", 0), (base + "state", 0)])
    print("Live MQTT connected", flush=True)


def valid_telemetry(packet, now):
    # Reject packets with invalid counters, timestamps, or sensor ranges.
    for key in ("in", "out", "epoch", "entry_blocked", "exit_blocked", "uncertain"):
        if type(packet[key]) is not int or not 0 <= packet[key] < 2**32:
            return False
    if abs(now - packet["epoch"]) > TELEMETRY["clock_skew_seconds"]:
        return False
    for key, (low, high) in SENSORS.items():
        value = packet[key]
        if value is not None and (type(value) not in (float, int) or not low <= value <= high):
            return False
    return True


def receive(client, userdata, message):
    # Validate each MQTT message, update control state, and persist readings.
    global session, engine
    if message.retain or len(message.payload) > TELEMETRY["max_packet_bytes"]:
        return
    try:
        packet = json.loads(message.payload)
        if not isinstance(packet, dict) or packet.get("matrix") != PROTOCOL:
            return
        boot, seq = packet["boot"], packet["seq"]
        if not re.fullmatch("[0-9a-f]{16}", boot) or type(seq) is not int or not 0 < seq < 2**32:
            return
        now = int(time.time())
        with lock, db:
            if message.topic == base + "state":
                if isinstance(packet.get("led"), str) and type(packet.get("fan")) is bool and type(packet.get("pwm")) is int:
                    storage.save_acknowledgement(db, boot, seq, now, packet, TELEMETRY["ack_seconds"])
                return
            if message.topic != base + "telemetry" or not valid_telemetry(packet, now):
                return
            if seq <= storage.last_sequence(db, boot):
                return
            if boot != session:
                session, engine = boot, Controller()

            cars = packet["in"] - packet["out"]
            # Gate blockage is reported separately and does not invalidate a valid
            # cumulative count. Only an impossible negative occupancy is excluded.
            uncertain = cars < 0
            result = engine.process_air_quality_reading(
                packet["epoch"], packet["pm25"], cars, uncertain, packet["humidity"], packet["temperature"]
            )
            # Only the outgoing fan duty changes. The controller keeps its own history.
            duty = result["pwm"] if manual_pwm is None or packet["pm25"] is None else manual_pwm
            row = {**packet, **result, "cars": None if uncertain else cars,
                   "command_pwm": duty, "manual_pwm": manual_pwm}
            storage.save_reading(db, boot, seq, now, row)
            command = f"{boot}:{seq}:M{PROTOCOL}:{result['led']}:{duty}"
            client.publish(base + "command", command)
    except (ValueError, TypeError, KeyError, OverflowError):
        logging.warning("Malformed packet skipped")


def records(limit):
    # Read the latest dashboard rows under the database lock.
    with lock:
        return storage.records(db, limit)


class Handler(BaseHTTPRequestHandler):
    """Handle requests from the dashboard while MQTT runs in the background."""

    def do_POST(self):
        global manual_pwm
        if self.path != "/api/fan":
            return self.send_error(404)
        # A cross-origin form cannot supply this custom header.
        if self.headers.get("X-Fan-Control") != "1" or self.headers.get_content_type() != "application/json":
            return self.send_error(403)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 128:
                raise ValueError
            duty = json.loads(self.rfile.read(size))["pwm"]
            if duty is not None and (type(duty) is not int or not 0 <= duty <= 255):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return self.send_error(400)
        with lock:
            manual_pwm = duty
        self.send_response(204)
        self.end_headers()

    def do_GET(self):
        # Serve dashboard assets and JSON/CSV data endpoints.
        path = self.path.split("?")[0]
        if path == "/api":
            data = json.dumps(
                dict(protocol=PROTOCOL, manual_pwm=manual_pwm, broker=client is not None and client.is_connected(),
                     now=int(time.time()), rows=records(DASHBOARD["history_rows"]))
            ).encode()
            content_type = "application/json"
        elif path == "/constants.json":
            data = json.dumps(PUBLIC_SETTINGS).encode()
            content_type = "application/json"
        elif path == "/recent.csv":
            rows = records(DASHBOARD["export_rows"])
            csv_buffer = io.StringIO()
            if rows:
                fields = list(dict.fromkeys(key for row in rows for key in row))
                writer = csv.DictWriter(csv_buffer, fieldnames=fields)
                writer.writeheader()
                for row in reversed(rows):
                    row["ack"] = json.dumps(row["ack"])
                    writer.writerow(row)
            data = csv_buffer.getvalue().encode()
            content_type = "text/csv"
        elif path in ("/", "/style.css", "/script.js"):
            filename, content_type = {
                "/": ("index.html", "text/html; charset=utf-8"),
                "/style.css": ("style.css", "text/css; charset=utf-8"),
                "/script.js": ("script.js", "text/javascript; charset=utf-8"),
            }[path]
            data = (Path(__file__).parent / "index" / filename).read_bytes()
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        # Keep the dashboard service quiet by suppressing default HTTP logs.
        pass


if __name__ == "__main__":
    # Start MQTT processing when credentials are configured, then serve HTTP.
    if os.environ.get("MQTT_PASSWORD"):
        client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2, client_id="preventive-cloud"
        )
        client.username_pw_set("backend", os.environ["MQTT_PASSWORD"])
        client.on_connect = connect
        client.on_message = receive
        client.connect_async("127.0.0.1", SERVER["mqtt_port"], SERVER["keepalive_seconds"])
        client.loop_start()
    ThreadingHTTPServer(("127.0.0.1", SERVER["http_port"]), Handler).serve_forever()
