"""Offline checks for controller transitions and shared configuration."""

import unittest
from copy import deepcopy

from util import demo
from control import Controller
from util.generate_firmware import HEADER, render
from util.settings import CLEAR_SECONDS, CONFIG, OUTPUTS, PM25, PUBLIC_SETTINGS, TRAFFIC, TREND, validate


class ControlTests(unittest.TestCase):
    def test_demo(self):
        demo.check_bands()
        demo.check_forecast()
        demo.check_relay()

    def test_recovery_interrupted(self):
        start, release = TRAFFIC["start_cars"], TRAFFIC["release_cars"]
        pm = PM25["release"]
        for high_pm, cars in ((pm, release + 1), ((pm + PM25["moderate"]) / 2, release)):
            with self.subTest(pm=high_pm, cars=cars):
                controller = Controller()
                controller.step(0, pm, start)
                controller.step(1, pm, release)
                decision = controller.step(2, high_pm, cars)
                self.assertTrue(decision["fan"])
                self.assertIn(f"≤ {pm}", decision["reason"])
                for t in range(3, 3 + CLEAR_SECONDS):
                    self.assertEqual(controller.step(t, pm, release)["mode"], "Recovery")
                self.assertFalse(controller.step(3 + CLEAR_SECONDS, pm, release)["fan"])

    def test_gap_restarts_recovery_and_untrusted_count_is_ignored(self):
        controller = Controller()
        start = TRAFFIC["start_cars"]
        controller.step(0, 0, start)
        controller.step(1, 0, 0)
        after_gap = 2 + max(CLEAR_SECONDS, TREND["max_gap_seconds"])
        for t in range(after_gap, after_gap + CLEAR_SECONDS):
            self.assertTrue(controller.step(t, 0, start, uncertain=True)["fan"])
        self.assertFalse(controller.step(after_gap + CLEAR_SECONDS, 0, start, uncertain=True)["fan"])

    def test_firmware_and_dashboard_outputs(self):
        self.assertEqual(HEADER.read_text(encoding="utf-8"), render(),
                         "Regenerate the header with python util/generate_firmware.py")
        for output in OUTPUTS.values():
            self.assertEqual(PUBLIC_SETTINGS["outputs"][output["code"]], output)

    def test_invalid_settings(self):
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
