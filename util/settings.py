"""Load and validate the shared settings once at startup."""

import json
import re
from pathlib import Path


def validate(config):
    # Validate thresholds, timing, pins, and output definitions.
    def require(condition, message):
        # Raise a configuration error when a requirement is not met.
        if not condition:
            raise ValueError(f"constants.json: {message}")

    def number(value):
        # Accept only JSON numbers, excluding booleans.
        return type(value) in (int, float)

    for key in ("temperature", "humidity", "pm25"):
        low, high = config["sensors"][key]
        require(type(low) is type(high) is int and low < high, f"invalid {key} range")
    pm = config["pm25"]
    require(all(number(pm[k]) for k in ("release", "moderate", "severe"))
            and 0 <= pm["release"] < pm["moderate"] < pm["severe"] <= config["sensors"]["pm25"][1],
            "expected 0 <= release < moderate < severe within the PM2.5 range")
    rh = config["high_humidity_percent"]
    require(number(rh) and 0 <= rh <= 100, "invalid humidity threshold")
    traffic = config["traffic"]
    start, release = traffic["start_cars"], traffic["release_cars"]
    require(type(start) is type(release) is int and 0 <= release < start,
            "expected 0 <= release_cars < start_cars")

    busy, full = traffic["busy_cars"], traffic["full_cars"]
    require(type(busy) is type(full) is int and start < busy < full, "invalid traffic bands")
    c = config["climate"]
    require(all(number(c[k]) for k in ("warm_c", "hot_c", "alert_c", "dry_percent"))
            and 0 <= c["warm_c"] < c["hot_c"] < c["alert_c"] <= config["sensors"]["temperature"][1]
            and 0 <= c["dry_percent"] < rh, "invalid climate bands")

    trend, telemetry, device = config["trend"], config["telemetry"], config["device"]
    clear = config["clear_seconds"]
    require(type(clear) is int and clear > 0, "clear_seconds must be a positive integer")
    for section in (trend, telemetry, device, config["dashboard"], config["server"]):
        for key, value in section.items():
            if key not in ("topic_prefix", "pins"):
                require(type(value) is int and value > 0, f"{key} must be a positive integer")
    interval = telemetry["interval_seconds"]
    window = trend["window_seconds"]
    require(interval <= trend["max_gap_seconds"] and
            3 <= trend["min_samples"] <= window // interval + 1 and
            trend["min_span_seconds"] <= window - window % interval,
            "trend cannot be fitted with this sample interval, window and minimums")
    require(re.fullmatch(r"[A-Za-z0-9_/-]+/", telemetry["topic_prefix"]), "invalid topic prefix")
    pins = device["pins"]
    require(all(type(pin) is int and pin >= 0 for pin in pins.values())
            and len(set(pins.values())) == len(pins), "invalid or repeated GPIO pins")

    codes = set()
    outputs = config["outputs"]
    require(set(outputs) == {"normal", "unavailable", "preventive", "moderate", "severe", "humid", "anomaly"},
            "expected seven output states")
    for name, output in outputs.items():
        code, pwm = output["code"], output["pwm"]
        require(isinstance(code, str) and re.fullmatch("[a-zA-Z]", code) and code not in codes,
                f"invalid or repeated LED code for {name}")
        codes.add(code)
        require(output["lamp"] in ("off", "red", "yellow", "green") and type(output["blink"]) is bool,
                f"invalid lamp for {name}")
        require(type(pwm) is int and 0 <= pwm <= 255
                and (pwm == 0) == (name in ("normal", "unavailable", "humid", "anomaly")), f"invalid PWM for {name}")
    require(outputs["unavailable"]["lamp"] == "off", "missing PM must turn off the LEDs")


CONFIG = json.loads(
    (Path(__file__).parents[1] / "constants" / "constants.json").read_text(encoding="utf-8")
)
# Validate once before exposing shared settings to the application.
validate(CONFIG)

CLIMATE = CONFIG["climate"]
PM25 = CONFIG["pm25"]
TRAFFIC = CONFIG["traffic"]
TREND = CONFIG["trend"]
OUTPUTS = CONFIG["outputs"]
TELEMETRY = CONFIG["telemetry"]
DASHBOARD = CONFIG["dashboard"]
SERVER = CONFIG["server"]
SENSORS = CONFIG["sensors"]
CLEAR_SECONDS = CONFIG["clear_seconds"]
HIGH_HUMIDITY = CONFIG["high_humidity_percent"]

PUBLIC_SETTINGS = {
    "pm25": PM25,
    "outputs": {output["code"]: output for output in OUTPUTS.values()},
    "forecast_seconds": TREND["forecast_seconds"],
    "max_gap_seconds": TREND["max_gap_seconds"],
    "stale_seconds": TELEMETRY["stale_seconds"],
    "log_rows": DASHBOARD["log_rows"],
    "poll_ms": DASHBOARD["poll_ms"],
    "timeout_ms": DASHBOARD["timeout_ms"],
}
