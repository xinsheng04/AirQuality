"""Run python3 demo.py offline. No broker, database or hardware is involved."""

from control import classify, Controller, LED_GREEN, LED_YELLOW, LED_BLINKING_YELLOW, LED_OFF

# Each case gives PM2.5, relative humidity, vehicles, expected LED and model demand.
cases = [
    (12, 65, 0, LED_GREEN, 15),
    (50, 81, 3, LED_YELLOW, 64),
    (150, 80, 3, LED_YELLOW, 74),
    (151, 80, 3, LED_BLINKING_YELLOW, 100),
    (None, None, 0, LED_OFF, None),
    (105, None, None, LED_YELLOW, 61),
]


def check_bands():
    """Check both boundaries, missing inputs, humidity labels and demand caps."""
    for pm, humidity, cars, expected_led, expected_demand in cases:
        decision = classify(pm, humidity, cars)  # A single reading has no forecast.
        assert (decision["led"], decision["fanspeed"]) == (
            expected_led,
            expected_demand,
        ), decision
        print(pm, humidity, cars, "=>", decision["mode"], expected_led, expected_demand)
    assert classify(49, 90, 20)["fanspeed"] == 45
    assert classify(150, 50, 80)["fanspeed"] == 90
    assert classify(90, 81, 0)["mode"] == "Moderate PM · high humidity"
    assert classify(90, 80, 0)["mode"] == "Moderate PM"


def check_forecast():
    """Hold occupancy and final PM constant so the trend is the only difference."""
    controller = Controller()  # Private history for this test.
    baseline = classify(45, 65, 2)  # Two cars add six points to the initial 15%.
    # index counts five-second intervals. pm rises three units each interval.
    for index, pm in enumerate([30, 33, 36, 39, 42, 45]):
        decision = controller.step(index * 5, pm, 2, rh=65)
        if index < 5:
            assert decision["forecast"] is None
    assert decision["slope"] == 36 and decision["forecast"] == 63
    assert baseline["fanspeed"] == 21 and decision["fanspeed"] == 31
    assert baseline["led"] == "G"
    assert decision["led"] == "g" and decision["fan"]
    print(
        "PM 45, two cars, forecast 63. Model demand rises from 21% to 31%. Green blinks and the relay turns on."
    )
    # A 25-second gap invalidates the fitted trend.
    assert controller.step(50, 45, 2)["forecast"] is None


def check_relay():
    """Check live commands separately from the single-reading model."""
    controller = Controller()
    assert not controller.step(0, 30, 5, uncertain=True)["fan"]
    assert controller.step(5, 30, 5)["fan"]
    for timestamp in range(10, 30, 5):
        assert controller.step(timestamp, 30, 3)["fan"]
    assert not controller.step(30, 30, 3)["fan"]
    assert controller.step(35, 150, 0)["led"] == LED_YELLOW
    assert controller.step(40, 151, 0)["led"] == "R"
    assert not controller.step(45, None, 5)["fan"]


if __name__ == "__main__":
    check_bands()
    check_forecast()
    check_relay()
    print("Checks passed. No commands sent.")
