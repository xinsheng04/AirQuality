"""Offline dashboard test with an isolated database and simulated MQTT packets."""
import json
import runpy
import sqlite3
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch


class TrafficTests(unittest.TestCase):
    def setUp(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        with patch("sqlite3.connect", return_value=db):
            self.server = runpy.run_module("server")

    def test_window(self):
        window = self.server["traffic"]
        self.assertIsNone(window.summary(100))
        window.observe(100, "a", 20, 17)
        window.observe(101, "a", 22, 18)
        window.observe(102, "a", 22, 18)
        window.observe(103, "b", 1, 0)
        self.assertEqual(window.summary(104), dict(since=100, entries=3, exits=1))
        self.assertEqual(window.summary(1001), dict(since=101, entries=3, exits=1))
        self.assertEqual(window.summary(1002), dict(since=102, entries=1, exits=0))
        self.assertEqual(window.summary(1004), dict(since=104, entries=0, exits=0))

    def test_occupancy(self):
        s = self.server
        client = Mock()
        now = int(time.time())
        for seq in (1, 2, 2):
            packet = dict(matrix=s["PROTOCOL"], boot="0123456789abcdef", seq=seq,
                          epoch=now, entry_blocked=0, exit_blocked=0, uncertain=0,
                          out=0, pm25=10, temperature=24, humidity=60)
            packet["in"] = seq
            s["receive"](client, None, SimpleNamespace(topic=s["base"]+"telemetry",
                         retain=False, payload=json.dumps(packet).encode()))
        self.assertEqual(client.publish.call_count, 2)
        self.assertEqual(s["records"](1)[0]["traffic"]["entries"], 1)
        with patch("time.time", return_value=now+905):
            row = s["records"](1)[0]
        self.assertEqual(row["traffic"]["entries"], 0)
        self.assertEqual(row["cars"], 2)
