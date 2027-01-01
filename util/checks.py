"""Installer checks. Run from the project root with python3 -m util.checks pre or post."""

import json
import re
import sys
import time
from math import ceil, isclose
from pathlib import Path
from urllib.request import urlopen

from constants.BackendConstants import (
    CLEAR_SECONDS, HIGH_HUMIDITY, OUTPUTS, PM25, PWM_LEVELS, SENSORS,
    SERVER, TELEMETRY, TRAFFIC, TREND,
)
from control import Controller, determine_air_quality_decision

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD_JS = ROOT / "constants/DashboardConstants.js"


def compare(name, expected, actual):
    if expected != actual:
        raise SystemExit(f"{name} mismatch: expected {expected!r}, found {actual!r}")


def check_constants():
    header = (ROOT / "constants/FirmwareConstants.h").read_text()
    js = DASHBOARD_JS.read_text()
    # Read the literal settings object without executing JavaScript.
    dashboard = json.loads(js.split("const settings =", 1)[-1].strip().removesuffix(";"))
    compare("Dashboard PWM levels", list(PWM_LEVELS), dashboard["pwm_levels"])
    for name in ("moderate", "severe"):
        compare(f"Dashboard PM25 {name}", PM25[name], dashboard["pm25"][name])
    for name in ("forecast_seconds", "max_gap_seconds"):
        compare(f"Dashboard {name}", TREND[name], dashboard[name])
    compare("Dashboard stale_seconds", TELEMETRY["stale_seconds"], dashboard["stale_seconds"])

    numbers = dict(re.findall(r"constexpr (?:unsigned|int) (\w+)\s*=\s*(\d+);", header))
    expected = {"PROTOCOL": TELEMETRY["protocol"],
                "INTERVAL_MS": TELEMETRY["interval_seconds"] * 1000,
                "STALE_MS": TELEMETRY["stale_seconds"] * 1000}
    for sensor in ("temperature", "humidity"):
        for suffix, bound in zip(("MIN", "MAX"), SENSORS[sensor]):
            expected[f"{sensor.upper()}_{suffix}"] = bound
    for name, value in expected.items():
        compare(f"Firmware {name}", str(value), numbers.get(name))
    prefix = TELEMETRY["topic_prefix"]
    compare("Firmware BASE", [prefix], re.findall(r'^#define BASE "([^"]+)"', header, re.M))
    acl = (ROOT / "live.acl").read_text()
    topics = re.findall(r"^topic (?:read|write) (\S+)", acl, re.M)
    compare("ACL topics", sorted([prefix + t for t in ("command", "state", "telemetry")] * 2),
            sorted(topics))

    codes = [v["code"] for v in OUTPUTS.values()]
    compare("Dashboard LED codes", sorted(codes), sorted(dashboard["outputs"]))
    lamps = re.findall(r"\{'(.)',\s*(-1|[A-Z]+_PIN),\s*(true|false)\}", header)
    compare("Firmware LED codes", sorted(codes), sorted(code for code, _, _ in lamps))
    for code, pin, blink in lamps:
        lamp = "off" if pin == "-1" else pin.removesuffix("_PIN").lower()
        compare(f"LED {code} (firmware vs dashboard)",
                dict(lamp=lamp, blink=blink == "true"), dashboard["outputs"][code])
    print("Shared settings agree.")


def check_bands():
    # Verify PM thresholds map to the expected hardware states.
    moderate, severe = PM25["moderate"], PM25["severe"]
    for pm, state in [(0, "normal"), (moderate, "moderate"), (severe, "moderate"),
                      (severe + 1, "severe"), (None, "unavailable")]:
        decision = determine_air_quality_decision(pm, HIGH_HUMIDITY, 0)
        assert decision["led"] == OUTPUTS[state]["code"], decision
        print(pm, "=>", decision["mode"], decision["led"])
    assert determine_air_quality_decision(moderate, HIGH_HUMIDITY, 0)["mode"] == "moderate"
    assert "moderate_humid" == determine_air_quality_decision(moderate, HIGH_HUMIDITY + 1, 0)["mode"]
    assert determine_air_quality_decision(moderate, None, None)["led"] == OUTPUTS["moderate"]["code"]


def check_forecast():
    # Verify the trend forecast activates preventive ventilation.
    controller = Controller()
    interval = TELEMETRY["interval_seconds"]
    steps = max(TREND["min_samples"] - 1, ceil(TREND["min_span_seconds"] / interval))
    rate = PM25["moderate"] / (2 * TREND["window_seconds"])
    final_pm = PM25["moderate"] - rate * min(interval, TREND["forecast_seconds"] / 2)
    for index in range(steps + 1):
        pm = final_pm - (steps - index) * interval * rate
        decision = controller.process_air_quality_reading(index * interval, pm, 0)
        if index < steps:
            assert decision["forecast"] is None
    assert isclose(decision["slope"], round(60 * rate, 2), abs_tol=0.01)
    expected = final_pm + TREND["forecast_seconds"] * rate
    assert isclose(decision["forecast"], round(expected, 2), abs_tol=0.01)
    assert not determine_air_quality_decision(final_pm, None, 0)["fan"]
    assert decision["led"] == OUTPUTS["preventive"]["code"] and decision["fan"]
    print(f"PM {final_pm:g}, forecast {decision['forecast']}: {decision['mode']}")
    after_gap = steps * interval + TREND["max_gap_seconds"] + 1
    assert controller.process_air_quality_reading(after_gap, final_pm, 0)["forecast"] is None


def check_recovery():
    # Verify recovery requires stable pollution and occupancy readings.
    controller = Controller()
    pm = PM25["release"]
    start, release = TRAFFIC["start_cars"], TRAFFIC["release_cars"]
    assert not controller.process_air_quality_reading(0, pm, start, uncertain=True)["fan"]
    assert not controller.process_air_quality_reading(1, pm, start - 1)["fan"]
    assert controller.process_air_quality_reading(2, pm, start)["fan"]
    for elapsed in range(CLEAR_SECONDS):
        assert controller.process_air_quality_reading(3 + elapsed, pm, release)["fan"]
    assert not controller.process_air_quality_reading(3 + CLEAR_SECONDS, pm, release)["fan"]
    assert controller.process_air_quality_reading(4 + CLEAR_SECONDS, PM25["severe"] + 1, 0)["led"] == OUTPUTS["severe"]["code"]
    assert not controller.process_air_quality_reading(5 + CLEAR_SECONDS, None, start)["fan"]


def check_server():
    base = f"http://127.0.0.1:{SERVER['http_port']}/"
    for _ in range(15):
        try:
            with urlopen(base + "api", timeout=2) as response:
                data = json.load(response)
            with urlopen(base + DASHBOARD_JS.name, timeout=2) as response:
                if ("rows" in data and data.get("protocol") == TELEMETRY["protocol"]
                        and response.read() == DASHBOARD_JS.read_bytes()):
                    print(f"Dashboard ready at {base} with {len(data['rows'])} readings.")
                    return
        except (OSError, ValueError):
            pass
        time.sleep(1)
    raise SystemExit("Could not verify the dashboard API and JavaScript settings.")


if __name__ == "__main__":
    if sys.argv[1:] == ["pre"]:
        check_constants()
        check_bands()
        check_forecast()
        check_recovery()
        print("Controller checks passed.")
    elif sys.argv[1:] == ["post"]:
        check_server()
    else:
        raise SystemExit("Usage: python3 -m util.checks pre|post")
