"""Turn the acquired measurements into an LED output and fan control.

The dashboard preview calls classify() with a single reading. Live telemetry goes
through Controller.step() first so it can use the recent PM2.5 trend.
"""

from collections import deque

# Concentrations are in µg/m³.
# Threshold | PM2.5 status | Live LED       | Relay
# ----------|--------------|----------------|--------
# <50       | Normal       | Green          | OFF
# <50       | Preventive   | Green blinking | ON
# <50       | Recovery     | Green blinking | ON
# 50-150    | Moderate     | Yellow         | ON
# >150      | Severe       | Red            | ON
# None      | Unavailable  | OFF            | OFF

MODERATE_LIMIT = 50  # The moderate air quality status threshold starts here.
SEVERE_LIMIT = 150  # The severe air quality status threshold starts here.
HIGH_HUMIDITY_LIMIT = 80  # Humidity above 80% triggers an additional warning during moderate pollution.

# The relay switches fully ON or OFF. fanspeed remains the calculated demand.
START_CARS = 5  # Start early for five reliably counted vehicles.
RELEASE_CARS = 3  # Require occupancy to fall before switching off.
RELEASE_PM = 40  # PM2.5 recovery threshold in µg/m³.
CLEAR_SECONDS = 20  # Require continuous recovery to avoid rapid switching.

# LED behavior constants
# The single-reading preview keeps the original LED codes. Live outputs are selected in step().
LED_GREEN: str = "G"
LED_YELLOW: str = "Y"
LED_BLINKING_YELLOW: str = "y"
LED_OFF: str = "X"
LED_RED: str = "R"
LED_BLINKING_GREEN: str = "g"

def classify(
    pm: float | None,
    rh: float | None,
    vehicle_count: int | None,
    forecast: float | None = None,
    pmTrendIsRising: bool = False
) -> dict:
    """Choose an LED response for PM reading and estimate how much ventilation to request.

    - pm is measured PM2.5
    - rh is relative humidity (%)
    - vehicle_count is the estimated vehicle count derived by subtracting vehicles counted by IR sensor 2 from IR sensor 1. 
        vehicle_count = IR1_count (entry) - IR2_count (exit)
    - forecast is projected PM2.5 reading for the next 30 seconds
    - pmTrendIsRising: indicates if the PM2.5 trend is rising
    The prediction raises the calculated demand and can start the relay in step().
    """
    notes = []  # Explain why a reading was excluded without hiding other measurements.
    if rh is None:
        notes.append("Humidity unavailable")
    if vehicle_count is None:
        notes.append("Vehicle count excluded")

    # Cap occupancy's contribution at ten cars.
    counted_vehicles = 0 if vehicle_count is None else min(vehicle_count, 10)

    def build_dashboard_record(mode, led, fanspeed, reason, pic):
        """Build a dashboard record and board command.

        - mode: identifies the current air quality classification
        - reason: explains the selected classification or ventilation demand.
        - led: specifies which LED should illuminate and whether it should blink.
        - fanspeed: calculated demand percentage. The relay receives a separate ON/OFF command.
        - pic: recommends an action for the person in charge
        """
        return dict(
            mode=mode,
            led=led,
            fanspeed=fanspeed,
            reason=reason,
            pic=pic,
            quality=" · ".join(notes) or "Inputs available",
        )

    # Missing data should be indicated on the dashboard, but it cannot be used to make a decision.
    # Switch off all LEDs in that case
    if pm is None:
        return build_dashboard_record(
            "Unavailable",
            LED_OFF,
            None,
            "Waiting for PM data",
            "Check the sensor and power supply.",
        )
    if pm > SEVERE_LIMIT:
        return build_dashboard_record(
            "Severe PM2.5",
            LED_BLINKING_YELLOW,
            100,
            "PM above 150",
            "Warn drivers and request a tunnel assessment by the PIC.",
        )
    if pm >= MODERATE_LIMIT:
        # High humidity adds context. It cannot establish the cause of the particles.
        mode = (
            "Moderate PM · high humidity"
            if rh is not None and rh > HIGH_HUMIDITY_LIMIT
            else "Moderate PM"
        )
        humidity_note = (
            "unavailable"
            if rh is None
            else "above 80%" if rh > HIGH_HUMIDITY_LIMIT else "at or below 80%"
        )
        # Start at 55%, add three points per car and about one per 10 µg/m³ above 50.
        demand = min(90, 55 + 3 * counted_vehicles + round((pm - MODERATE_LIMIT) * 0.1))
        return build_dashboard_record(
            mode,
            LED_YELLOW,
            demand,
            "PM from 50 to 150 with RH " + humidity_note,
            "Monitor visibility and review the logged alert.",
        )

    # Act early in the model while the current reading still qualifies for green.
    early = pmTrendIsRising and forecast is not None and forecast >= MODERATE_LIMIT
    demand = min(45, 15 + 3 * counted_vehicles + (10 if early else 0))
    return build_dashboard_record(
        "Normal / idle",
        LED_GREEN,
        demand,
        (
            "Rising PM forecast reaches 50. Baseline raised."
            if early
            else "PM below 50. Baseline scales with occupancy."
        ),
        (
            "Continue monitoring."
            if not notes
            else "Continue monitoring and check missing inputs."
        ),
    )


class Controller:
    """Keep up to one minute of PM history for the current ESP32 boot."""

    def __init__(self):
        """Start with no trend. A reboot creates a new controller."""
        self.samples = deque()  # Pairs of Unix seconds and PM2.5, oldest first.

        self.requested = False  # Last relay request for this ESP32 boot.
        self.clear_since = None  # Time at which continuous recovery started.

    def step(self, t, pm, occupancy, uncertain=False, rh=None):
        """Process a reading taken at Unix time t (seconds).
        pm is PM2.5 in µg/m³ and rh is humidity in percent. occupancy is entries
        minus exits. uncertain tells us to exclude a potentially incorrect count.
        """
        history = self.samples  # This references the same queue across calls.
        # A gap, a missing value or a clock reversal breaks the trend.
        if pm is None or (history and not 0 < t - history[-1][0] <= 12):
            history.clear()
            self.clear_since = None

        # Estimated change in µg/m³ per second. None means too little data.
        slope = None
        # Expected PM2.5 after another 30 seconds at this rate.
        forecast = None
        
        if pm is not None:
            history.append((t, pm))
            # Keep only the last 60 seconds of history. The oldest reading is at index 0.
            while t - history[0][0] > 60:
                history.popleft()

            # Require six points over at least 25 seconds before fitting a line.
            # Use a linear regression model to estimate the PM2.5 trend.
            if len(history) >= 6 and t - history[0][0] >= 25:
                # Each pair contains a timestamp and a concentration. Centering time
                # keeps the calculation independent of the absolute Unix date.
                mean_time = sum(timestamp for timestamp, _ in history) / len(history)
                # The centered times sum to zero, so the mean PM term cancels.
                cross_product = sum(
                    (timestamp - mean_time) * value for timestamp, value in history
                )
                time_spread = sum(
                    (timestamp - mean_time) ** 2 for timestamp, _ in history
                )
                slope = cross_product / time_spread
                # Anchor the projection to the latest measurement and clamp at zero.
                forecast = max(0, pm + 30 * slope)

        # Compare against two readings ago to avoid boosting on an old upward trend.
        # slope is not None: sufficient data to fit a line
        # slope > 0: the fitted line is rising
        # pm > history[-3][1]: the current reading is higher than two readings ago
        rising = slope is not None and slope > 0 and pm > history[-3][1]
        decision = classify(pm, rh, None if uncertain else occupancy, forecast, rising)
        # Preserve the demand calculation above. The mechanical relay needs a separate boolean.
        early = rising and forecast is not None and forecast >= MODERATE_LIMIT
        traffic = not uncertain and occupancy >= START_CARS
        decision["fan"] = pm is not None and (pm >= MODERATE_LIMIT or early or traffic)
        if decision["led"] == LED_BLINKING_YELLOW:
            decision["led"] = LED_RED
        elif decision["led"] == LED_GREEN and decision["fan"]:
            decision["led"] = LED_BLINKING_GREEN
            if early:
                decision["mode"] = "Preventive · forecast"
            else:
                decision.update(mode="Preventive · traffic", reason=f"At least {START_CARS} vehicles inside.")

        # An invalid PM reading immediately cancels the relay request.
        # Ignore untrusted occupancy rather than trapping the fan on a stale count.
        if pm is None or decision["fan"] or not self.requested:
            self.clear_since = None
        else:
            recovered = pm <= RELEASE_PM and (uncertain or occupancy <= RELEASE_CARS)
            if not recovered:
                self.clear_since = None
            elif self.clear_since is None:
                self.clear_since = t
            if self.clear_since is None or t - self.clear_since < CLEAR_SECONDS:
                reason = (
                    "Waiting for PM ≤ 40 and reliable occupancy ≤ 3 (if available)."
                    if self.clear_since is None
                    else "Checking for 20 seconds of stable recovery."
                )
                decision.update(mode="Recovery", led=LED_BLINKING_GREEN, fan=True, reason=reason)
        self.requested = decision["fan"]

        # Display the trend per minute. Only round after making the decision.
        return dict(
            decision,
            slope=None if slope is None else round(slope * 60, 2),
            forecast=None if forecast is None else round(forecast, 2),
        )
