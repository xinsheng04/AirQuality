"""Select the LED and ventilation command for each reading."""

from collections import deque

from util.settings import CLEAR_SECONDS, HIGH_HUMIDITY, OUTPUTS, PM25, TRAFFIC, TREND


def build_ventilation_command(state):
    # Translate an air-quality state into the LED and fan command.
    output = OUTPUTS[state]
    return {"led": output["code"], "fan": output["pwm"] > 0}


def build_air_quality_decision(state, mode, reason, pic, quality_notes):
    # Build the common response returned by the air-quality decision pipeline.
    return dict(
        **build_ventilation_command(state), mode=mode, reason=reason, pic=pic,
        quality=" · ".join(quality_notes) or "Inputs available",
    )


def determine_air_quality_decision(
    pm: float | None,
    rh: float | None,
    vehicle_count: int | None,
    forecast: float | None = None,
    rising: bool = False,
) -> dict:
    """Choose the requested output before applying the recovery delay."""
    # Collect notes for readings that cannot be fully trusted.
    notes = []
    if rh is None:
        notes.append("Humidity unavailable")
    if vehicle_count is None:
        notes.append("Vehicle count excluded")

    moderate, severe = PM25["moderate"], PM25["severe"]
    if pm is None:
        return build_air_quality_decision(
            "unavailable", "Unavailable", "Waiting for PM data",
            "Check the sensor and power supply.", notes,
        )
    if pm > severe:
        return build_air_quality_decision(
            "severe", "Unhealthy", f"PM above {severe}",
            "Warn drivers and request a tunnel assessment by the PIC.", notes,
        )
    if pm >= moderate:
        humid = rh is not None and rh > HIGH_HUMIDITY
        humidity_note = "unavailable"
        if rh is not None:
            relation = "above" if humid else "at or below"
            humidity_note = f"{relation} {HIGH_HUMIDITY}%"
        return build_air_quality_decision(
            "moderate",
            "Unhealthy for Sensitive Groups · high humidity"
            if humid else "Unhealthy for Sensitive Groups",
            f"PM from {moderate} to {severe} with RH {humidity_note}",
            "Monitor visibility and review the logged alert.", notes,
        )

    pic = "Continue monitoring and check missing inputs." if notes else "Continue monitoring."
    if rising and forecast is not None and forecast >= moderate:
        return build_air_quality_decision(
            "preventive", "Preventive · forecast",
            f"Rising PM forecast reaches {moderate}.", pic, notes,
        )
    if vehicle_count is not None and vehicle_count >= TRAFFIC["start_cars"]:
        return build_air_quality_decision(
            "preventive", "Preventive · traffic",
            f"At least {TRAFFIC['start_cars']} vehicles inside.", pic, notes,
        )
    return build_air_quality_decision("normal", "Normal / idle", f"PM below {moderate}.", pic, notes)


class Controller:
    """Track trend and continuous recovery for one ESP32 boot."""

    def __init__(self):
        # Keep recent samples and recovery state for this controller boot.
        self.samples = deque()
        self.requested = False
        self.clear_since = None

    def _calculate_pm25_trend(self, t, pm):
        # Fit a short linear trend and forecast the upcoming PM reading.
        history = self.samples
        if pm is None or (history and not 0 < t - history[-1][0] <= TREND["max_gap_seconds"]):
            history.clear()
            self.clear_since = None
        if pm is None:
            return None, None, False

        history.append((t, pm))
        while t - history[0][0] > TREND["window_seconds"]:
            history.popleft()
        if len(history) < TREND["min_samples"] or t - history[0][0] < TREND["min_span_seconds"]:
            return None, None, False

        # Center timestamps so the fit is independent of the Unix epoch.
        mean_time = sum(timestamp for timestamp, _ in history) / len(history)
        cross_product = sum((timestamp - mean_time) * value for timestamp, value in history)
        time_spread = sum((timestamp - mean_time) ** 2 for timestamp, _ in history)
        slope = cross_product / time_spread
        forecast = max(0, pm + TREND["forecast_seconds"] * slope)
        rising = slope > 0 and pm > history[-3][1]
        return slope, forecast, rising

    def _determine_recovery_reason(self, t, pm, cars):
        # Hold the alert until pollution and occupancy remain clear.
        if pm > PM25["release"] or (cars is not None and cars > TRAFFIC["release_cars"]):
            self.clear_since = None
            return (f"Waiting for PM ≤ {PM25['release']} and reliable occupancy "
                    f"≤ {TRAFFIC['release_cars']} (if available).")
        if self.clear_since is None:
            self.clear_since = t
        if t - self.clear_since < CLEAR_SECONDS:
            return f"Checking for {CLEAR_SECONDS} seconds of stable recovery."
        return None

    def process_air_quality_reading(self, t, pm, occupancy, uncertain=False, rh=None):
        # Process one reading and apply the recovery delay when needed.
        cars = None if uncertain else occupancy
        slope, forecast, rising = self._calculate_pm25_trend(t, pm)
        decision = determine_air_quality_decision(pm, rh, cars, forecast, rising)

        if pm is None or decision["fan"] or not self.requested:
            self.clear_since = None
        else:
            reason = self._determine_recovery_reason(t, pm, cars)
            if reason:
                decision.update(build_ventilation_command("preventive"), mode="Recovery", reason=reason)
        self.requested = decision["fan"]
        return dict(
            decision,
            slope=None if slope is None else round(slope * 60, 2),
            forecast=None if forecast is None else round(forecast, 2),
        )
