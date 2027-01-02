"""Offline checks for controller transitions and shared configuration."""

import unittest
from copy import deepcopy

from util import demo
from control import Controller, weighted_pm_slope
from util.generate_firmware import HEADER, render
from util.settings import CLEAR_SECONDS, CONFIG, OUTPUTS, PM25, PUBLIC_SETTINGS, TRAFFIC, TREND, validate


class ControlTests(unittest.TestCase):
    def test_demo(self):
        # Run the controller's offline behavior checks.
        demo.check_bands()
        demo.check_forecast()
        demo.check_recovery()

    def test_recovery_interrupted(self):
        read = Controller().process_air_quality_reading
        self.assertFalse(read(0, 45, 0)["fan"])
        read(1, 50, 0)
        self.assertEqual(read(2, 45, 0)["pwm"], 102)
        read(3, 40, 0)
        self.assertEqual(read(13, 50, 0)["pwm"], 179)
        for t in range(14, 34):
            self.assertEqual(read(t, 49, 0)["pwm"], 102)
        self.assertFalse(read(34, 49, 0)["fan"])

    def test_first_below_threshold_starts_timer(self):
        read = Controller().process_air_quality_reading
        read(0, 50, 0)
        for t in (3, 6, 9, 12, 15, 18, 21):
            d = read(t, 49, 0)
            self.assertEqual((d["pwm"], d["led"], d["mode"]), (102, "g", "Recovery"))
            self.assertIn(f"{t - 3} of 20 seconds", d["reason"])
        self.assertFalse(read(24, 49, 0)["fan"])

    def test_forecast_alone_does_not_arm_recovery(self):
        read = Controller().process_air_quality_reading
        for t in range(0, 28, 3):
            d = read(t, 10 + t, 0)
        self.assertEqual((d["forecast"], d["pwm"]), (67, 179))
        self.assertFalse(read(30, 20, 0)["fan"])

    def test_independent_demands(self):
        read = Controller().process_air_quality_reading
        self.assertEqual(read(0, 20, 8)["pwm"], 255)
        self.assertEqual(read(1, 20, 2)["pwm"], 0)
        self.assertEqual(read(2, 20, 0, temperature=38)["pwm"], 179)
        self.assertFalse(read(3, 20, 0, temperature=30)["fan"])
        self.assertEqual(read(4, 151, 3)["pwm"], 255)
        for t in range(5, 26):
            self.assertEqual(read(t, 30, 8)["pwm"], 255)
        self.assertFalse(read(26, 30, 0)["fan"])

    def test_missing_pm_interrupts_clear_time(self):
        read = Controller().process_air_quality_reading
        read(0, 150, 0)
        read(1, 30, 0)
        self.assertFalse(read(11, None, 8)["fan"])
        for t in (12, 22, 31):
            result = read(t, 30, 0, rh=85)
            self.assertEqual((result["pwm"], result["led"]), (102, "y"))
        self.assertFalse(read(32, 30, 0)["fan"])

    def test_gap_restarts_recovery_and_untrusted_count_is_ignored(self):
        # Confirm gaps restart recovery and uncertain occupancy is ignored.
        controller = Controller()
        start = TRAFFIC["start_cars"]
        controller.process_air_quality_reading(0, 50, start)
        controller.process_air_quality_reading(1, 0, 0)
        after_gap = 2 + max(CLEAR_SECONDS, TREND["max_gap_seconds"])
        for t in range(after_gap, after_gap + CLEAR_SECONDS):
            self.assertTrue(controller.process_air_quality_reading(t, 0, start, uncertain=True)["fan"])
        self.assertFalse(controller.process_air_quality_reading(after_gap + CLEAR_SECONDS, 0, start, uncertain=True)["fan"])

    def test_firmware_and_dashboard_outputs(self):
        # Keep generated firmware and public dashboard settings synchronized.
        self.assertEqual(HEADER.read_text(encoding="utf-8"), render(),
                         "Regenerate the header with python util/generate_firmware.py")
        for output in OUTPUTS.values():
            self.assertEqual(PUBLIC_SETTINGS["outputs"][output["code"]], output)

    def test_invalid_settings(self):
        # Ensure invalid configuration values are rejected.
        for section, key, value in [
            ("pm25", "moderate", True),
            ("pm25", "severe", PM25["moderate"]),
            ("traffic", "start_cars", TRAFFIC["release_cars"]),
            ("trend", "min_samples", 2),
            ("outputs", "severe", OUTPUTS["moderate"]),
        ]:
            with self.subTest(section=section, key=key):
                config = deepcopy(CONFIG)
                config[section][key] = value
                with self.assertRaises(ValueError):
                    validate(config)

    def test_thresholds(self):
        from control import determine_air_quality_decision as decide
        for count, duty in enumerate([0, 0, 0, 102, 102, 179, 179, 179, 255]):
            self.assertEqual(decide(10, 60, count)["pwm"], duty)
        for temp, rh, led, duty in [(33, 80, "G", 0), (34, 60, "Y", 102),
                                    (38, 60, "Y", 179), (40, 35, "r", 179),
                                    (30, 81, "y", 0), (38, 81, "y", 179)]:
            result = decide(10, rh, 0, temperature=temp)
            self.assertEqual((result["led"], result["pwm"]), (led, duty))
        self.assertEqual(decide(151, 90, 0, temperature=34)["led"], "R")
        self.assertEqual(decide(70, 45, 8)["pwm"], 255)
        self.assertEqual(decide(None, 35, 8, temperature=40)["pwm"], 0)

    def test_dive_after_long_rise(self):
        read = Controller().process_air_quality_reading
        for i, pm in enumerate(range(10, 171, 10)):
            read(3*i, pm, 0)
        for t, pm in [(51, 140), (54, 110), (57, 80), (60, 45)]:
            d = read(t, pm, 0)
            self.assertLess(d["slope"], 0)
            self.assertTrue(0 <= d["forecast"] < pm)
            self.assertEqual(d["pwm"], 179 if pm >= 50 else 102)
        read(63, 45, 0)
        d = read(66, 45, 0)
        self.assertEqual((d["forecast"], d["slope"], d["pwm"]), (45, 0, 102))

    def test_moderate_decline_and_reversal(self):
        read = Controller().process_air_quality_reading
        start = 1800000000
        for t in (0, 3, 7, 10, 14, 17, 20, 24, 27, 31):
            d = read(start+t, 100 - t, 0)
        self.assertEqual((d["slope"], d["forecast"]), (-60, 39))
        read(start+34, 72, 0)
        d = read(start+37, 75, 0)
        # The older decline still has some weight after two rising samples.
        self.assertEqual((d["slope"], d["forecast"]), (12.8, 81.4))

    def test_small_wobble_does_not_start_fan(self):
        read = Controller().process_air_quality_reading
        for i, pm in enumerate([45, 46, 47, 46]*12):
            d = read(i*3, pm, 0)
            self.assertFalse(d["fan"])

    def test_slowing_rise_and_sudden_plateau(self):
        read = Controller().process_air_quality_reading
        for i, pm in enumerate([20]*11 + [45, 49]):
            d = read(3*i, pm, 0)
        self.assertEqual((d["forecast"], d["pwm"]), (89, 179))
        self.assertEqual(read(39, 20, 0)["forecast"], 0)
        self.assertEqual(read(42, 20, 0)["forecast"], 20)

    def test_weighted_fit_by_elapsed_time(self):
        # An independent pairwise form of weighted least squares.
        readings = [(0, 20), (5, 70), (8, 65), (10, 60)]
        pairs = [(2 ** ((x + t - 20)/2.5), t-x, y-v)
                 for x, v in readings for t, y in readings if t > x]
        expected = (sum(w*dt*dy for w, dt, dy in pairs)
                    / sum(w*dt*dt for w, dt, dy in pairs))
        self.assertAlmostEqual(weighted_pm_slope(readings), expected)
        self.assertAlmostEqual(weighted_pm_slope(
            [(t + 1800000000, p) for t, p in readings]), expected)

    def test_old_spike_has_less_influence(self):
        def slope(spike):
            return weighted_pm_slope([(i*3, 40 if i == spike else 20) for i in range(21)])
        self.assertLess(abs(slope(0)), abs(slope(17)) / 1000)

    def test_initial_reversal_is_weighted(self):
        read = Controller().process_air_quality_reading
        for i, pm in enumerate([*range(10, 171, 10), 140]):
            d = read(i*3, pm, 0)
        self.assertEqual((d["forecast"], d["pwm"]), (112.43, 179))
