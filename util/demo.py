"""Offline controller checks, also used before deployment."""

from math import ceil, isclose

from control import Controller, classify
from util.settings import CLEAR_SECONDS, HIGH_HUMIDITY, OUTPUTS, PM25, TELEMETRY, TRAFFIC, TREND


def check_bands():
    moderate, severe = PM25["moderate"], PM25["severe"]
    for pm, state in [(0, "normal"), (moderate, "moderate"), (severe, "moderate"),
                      (severe + 1, "severe"), (None, "unavailable")]:
        decision = classify(pm, HIGH_HUMIDITY, 0)
        assert decision["led"] == OUTPUTS[state]["code"], decision
        print(pm, "=>", decision["mode"], decision["led"])
    assert classify(moderate, HIGH_HUMIDITY, 0)["mode"] == "Moderate PM"
    assert "high humidity" in classify(moderate, HIGH_HUMIDITY + 1, 0)["mode"]
    assert classify(moderate, None, None)["led"] == OUTPUTS["moderate"]["code"]


def check_forecast():
    controller = Controller()
    interval = TELEMETRY["interval_seconds"]
    steps = max(TREND["min_samples"] - 1, ceil(TREND["min_span_seconds"] / interval))
    rate = PM25["moderate"] / (2 * TREND["window_seconds"])
    final_pm = PM25["moderate"] - rate * min(interval, TREND["forecast_seconds"] / 2)
    for index in range(steps + 1):
        pm = final_pm - (steps - index) * interval * rate
        decision = controller.step(index * interval, pm, 0)
        if index < steps:
            assert decision["forecast"] is None
    assert isclose(decision["slope"], round(60 * rate, 2), abs_tol=0.01)
    expected = final_pm + TREND["forecast_seconds"] * rate
    assert isclose(decision["forecast"], round(expected, 2), abs_tol=0.01)
    assert not classify(final_pm, None, 0)["fan"]
    assert decision["led"] == OUTPUTS["preventive"]["code"] and decision["fan"]
    print(f"PM {final_pm:g}, forecast {decision['forecast']}: {decision['mode']}")
    after_gap = steps * interval + TREND["max_gap_seconds"] + 1
    assert controller.step(after_gap, final_pm, 0)["forecast"] is None


def check_relay():
    controller = Controller()
    pm = PM25["release"]
    start, release = TRAFFIC["start_cars"], TRAFFIC["release_cars"]
    assert not controller.step(0, pm, start, uncertain=True)["fan"]
    assert not controller.step(1, pm, start - 1)["fan"]
    assert controller.step(2, pm, start)["fan"]
    for elapsed in range(CLEAR_SECONDS):
        assert controller.step(3 + elapsed, pm, release)["fan"]
    assert not controller.step(3 + CLEAR_SECONDS, pm, release)["fan"]
    assert controller.step(4 + CLEAR_SECONDS, PM25["severe"] + 1, 0)["led"] == OUTPUTS["severe"]["code"]
    assert not controller.step(5 + CLEAR_SECONDS, None, start)["fan"]


if __name__ == "__main__":
    check_bands()
    check_forecast()
    check_relay()
    print("Checks passed. No commands sent.")
