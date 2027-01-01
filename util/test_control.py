"""Offline checks for controller transitions and shared configuration."""

import unittest
from copy import deepcopy

from util import demo
from control import Controller
from util.generate_firmware import HEADER, render
from util.settings import CLEAR_SECONDS, CONFIG, OUTPUTS, PM25, PUBLIC_SETTINGS, TRAFFIC, TREND, validate


class ControlTests(unittest.TestCase):
    def test_demo(self):
        # Run the controller's offline behavior checks.
        demo.check_bands()
        demo.check_forecast()
        demo.check_relay()

    def test_recovery_interrupted(self):
        # Confirm unsafe conditions interrupt recovery.
        start, release = TRAFFIC["start_cars"], TRAFFIC["release_cars"]
        pm = PM25["release"]
        for high_pm, cars in ((pm, release + 1), ((pm + PM25["moderate"]) / 2, release)):
            with self.subTest(pm=high_pm, cars=cars):
                controller = Controller()
                controller.process_air_quality_reading(0, pm, start)
                controller.process_air_quality_reading(1, pm, release)
                decision = controller.process_air_quality_reading(2, high_pm, cars)
                self.assertTrue(decision["fan"])
                if cars >= start:
                    self.assertEqual(decision["mode"], "Preventive — traffic")
                else:
                    self.assertIn(f"≤ {pm}", decision["reason"])
                for t in range(3, 3 + CLEAR_SECONDS):
                    self.assertEqual(controller.process_air_quality_reading(t, pm, release)["mode"], "Recovery")
                self.assertFalse(controller.process_air_quality_reading(3 + CLEAR_SECONDS, pm, release)["fan"])

    def test_gap_restarts_recovery_and_untrusted_count_is_ignored(self):
        # Confirm gaps restart recovery and uncertain occupancy is ignored.
        controller = Controller()
        start = TRAFFIC["start_cars"]
        controller.process_air_quality_reading(0, 0, start)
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
            ("pm25", "release", PM25["moderate"]),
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
