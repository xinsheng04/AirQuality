"""Offline SQLite and MQTT callback checks."""
import json
import runpy
from datetime import datetime, timezone
import sqlite3
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import storage
from util.settings import OUTPUTS, TELEMETRY


class StorageTests(unittest.TestCase):
    def setUp(self):
        # Use an isolated in-memory database for each test.
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)

    def legacy(self, name):
        # Create the legacy six-column table used by migration tests.
        self.db.execute(f"""CREATE TABLE {name}(id INTEGER PRIMARY KEY, boot TEXT,
                         seq INTEGER, ts INTEGER, body TEXT, ack TEXT, UNIQUE(boot,seq))""")

    def test_restart_preserves_utc_rows_and_legacy_data(self):
        # The UTC schema coexists with old tables. It does not migrate them.
        self.legacy("pm_log")
        with self.db:
            self.db.execute("INSERT INTO pm_log VALUES(7,'boot',1,10,'{}',NULL)")
        storage.initialize(self.db)
        when = datetime.fromtimestamp(100, timezone.utc)
        row = dict(cars=None, pm25=None, temperature=23, humidity=None,
                   forecast=None, slope=None, mode="Unavailable", led="X",
                   reason="Waiting", command_pwm=0, issuer="AUTO")
        with self.db:
            first = storage.save_reading(self.db, when, row)
            second = storage.save_reading(self.db, when, row)
        storage.initialize(self.db)
        self.assertEqual(self.db.execute("SELECT id FROM pm_log").fetchall(), [(7,)])
        self.assertLess(first, second)
        self.assertEqual([r["received_at"] for r in storage.records(self.db, 2)], [second, first])
        self.assertEqual(self.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_rollback(self):
        # Verify an incompatible schema leaves the original table unchanged.
        self.legacy("AQ_Telemetry")
        with self.db:
            self.db.execute("INSERT INTO AQ_Telemetry VALUES(1,'boot',1,10,'bad',NULL)")
        with self.assertRaises(sqlite3.OperationalError):
            storage.initialize(self.db)
        self.assertEqual(self.db.execute("SELECT body FROM AQ_Telemetry").fetchone(), ("bad",))

    def test_live(self):
        # Verify MQTT callbacks persist readings and acknowledge commands.
        with patch("sqlite3.connect", return_value=self.db):
            server = SimpleNamespace(**runpy.run_module("server"))
        clock = Mock()
        self.enterContext(patch.dict(server.receive.__globals__, datetime=clock))
        client = Mock()
        protocol = TELEMETRY["protocol"]
        normal = OUTPUTS["normal"]["code"]
        deadline = 100 + TELEMETRY["ack_seconds"]
        packet = dict(matrix=protocol, boot="0123456789abcdef", seq=1, epoch=100,
                      entry_blocked=0, exit_blocked=0, uncertain=0, out=0,
                      pm25=0, temperature=24, humidity=60)
        packet["in"] = 0

        def send(topic, now, **fields):
            msg = SimpleNamespace(topic=server.base + topic, retain=False,
                                  payload=json.dumps({**packet, **fields}).encode())
            clock.now.return_value = datetime.fromtimestamp(now, timezone.utc)
            with patch("time.time", return_value=now):
                server.receive(client, None, msg)

        send("telemetry", 100)
        send("telemetry", 100)
        # A blocked gate must remain visible without excluding a valid count.
        send("telemetry", 101, seq=2, entry_blocked=1, exit_blocked=1, uncertain=1)
        send("state", 100, led=OUTPUTS["severe"]["code"], fan=False)
        for now in (100, deadline, deadline + 1):
            send("state", now, led=normal, fan=False, pwm=0)
        self.assertEqual(client.publish.call_count, 2)
        client.publish.assert_called_with(
            server.base + "command", f"{packet['boot']}:2:M{protocol}:{normal}:0"
        )
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM AQ_Telemetry").fetchone()[0], 2)
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM AQ_Decision").fetchone()[0],
                         len(storage.COMMANDS))
        self.assertEqual(self.db.execute(
            "SELECT VehicleCount FROM AQ_Telemetry ORDER BY ReceivedAt DESC LIMIT 1"
        ).fetchone()[0], 0)
        newest, older = server.records(2)
        self.assertIsNone(newest["ack"])
        self.assertIs(older["fan"], False)
        self.assertEqual(older["ack"], dict(led=normal, fan=False, pwm=0, at=deadline))

        # Force off while PM rises, reject an incorrect PWM acknowledgement,
        # then restore automatic control without resetting the trend.
        with patch.dict(server.receive.__globals__, manual_pwm=0):
            for i in range(3, 14):
                now = 100 + 3 * i
                send("telemetry", now, seq=i, epoch=now, pm25=10 + 3*i)
            row = server.records(1)[0]
            self.assertGreater(row["forecast"], 50)
            self.assertEqual((row["auto_pwm"], row["pwm"]), (179, 0))
            send("state", now, seq=i, led=row["led"], fan=False, pwm=179)
            self.assertIsNone(server.records(1)[0]["ack"])
            send("state", now, seq=i, led=row["led"], fan=False, pwm=0)
            self.assertEqual(server.records(1)[0]["ack"]["pwm"], 0)
        send("telemetry", 142, seq=14, epoch=142, pm25=52)
        self.assertTrue(client.publish.call_args.args[1].endswith(":Y:179"))
        with patch.dict(server.receive.__globals__, manual_pwm=255):
            send("telemetry", 145, seq=15, epoch=145, pm25=None)
            self.assertTrue(client.publish.call_args.args[1].endswith(":X:0"))

        # Verify recovery reaches the dashboard and the outgoing MQTT command.
        for seq in range(16, 24):
            now = 148 + (seq - 16) * 3
            send("telemetry", now, seq=seq, epoch=now, pm25=49)
            row = server.records(1)[0]
            expected = ("g", 102) if seq < 23 else ("G", 0)
            self.assertEqual((row["led"], row["pwm"]), expected)
            self.assertTrue(client.publish.call_args.args[1].endswith(":%s:%d" % expected))
            if seq < 23:
                self.assertIn("below 50", row["reason"])
