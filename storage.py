"""SQLite storage for tunnel readings. Callers own the connection and transaction."""

import json
import sqlite3


def save_reading(db, boot, seq, now, row, reading_id=None):
    # Store the session, decision, and telemetry row in one transaction.
    db.execute(
        """INSERT INTO AQ_Session(DeviceBoot, FirstReceivedAt) VALUES (?, ?)
           ON CONFLICT(DeviceBoot) DO NOTHING""", (boot, now)
    )
    session_id = db.execute(
        "SELECT SessionID FROM AQ_Session WHERE DeviceBoot=?", (boot,)
    ).fetchone()[0]
    decision = (row["mode"], row["led"], row["fan"], row["reason"], row["pic"])
    db.execute(
        """INSERT INTO AQ_Decision
           (AirQualityMode, LEDCode, FanOn, Reason, ActionRecommendation)
           VALUES (?, ?, ?, ?, ?) ON CONFLICT DO NOTHING""", decision
    )
    decision_id = db.execute(
        """SELECT DecisionID FROM AQ_Decision
           WHERE AirQualityMode=? AND LEDCode=? AND FanOn=?
             AND Reason=? AND ActionRecommendation=?""", decision
    ).fetchone()[0]
    db.execute(
        """INSERT INTO AQ_Telemetry (
            ReadingID, SessionID, SequenceNo, ReceivedAt, EntryCount, ExitCount,
            VehicleCount, EntryBlocked, ExitBlocked, PM25, Temperature, Humidity,
            ForecastPM25, PMSlope, DecisionID, QualityNote, AutoPWM, CommandPWM, ManualPWM
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (reading_id, session_id, seq, now, row["in"], row["out"], row["cars"],
         row["entry_blocked"], row["exit_blocked"], row["pm25"], row["temperature"],
         row["humidity"], row["forecast"], row["slope"], decision_id,
         row["quality"], row.get("pwm"), row.get("command_pwm"), row.get("manual_pwm")),
    )


def initialize(db):
    """Upgrade either six-column schema atomically, preserving IDs and decisions."""
    # Create the current schema and migrate the legacy table when present.
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("BEGIN IMMEDIATE")
        tables = [name for name in ("pm_log", "AQ_Telemetry")
                  if db.execute(f"PRAGMA table_info({name})").fetchone()]
        if len(tables) > 1:
            raise RuntimeError("Both telemetry tables exist; reconcile them before upgrading.")
        legacy = False
        if tables:
            columns = [c[1] for c in db.execute(f"PRAGMA table_info({tables[0]})")]
            if columns == ["id", "boot", "seq", "ts", "body", "ack"]:
                db.execute(f"ALTER TABLE {tables[0]} RENAME TO AQ_Legacy")
                legacy = True
            elif tables[0] != "AQ_Telemetry" or "ReadingID" not in columns:
                raise RuntimeError("Unrecognized telemetry schema")

        db.execute("""CREATE TABLE IF NOT EXISTS AQ_Session (
            SessionID INTEGER PRIMARY KEY,
            DeviceBoot TEXT NOT NULL UNIQUE,
            FirstReceivedAt INTEGER NOT NULL
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS AQ_Decision (
            DecisionID INTEGER PRIMARY KEY,
            AirQualityMode TEXT NOT NULL,
            LEDCode TEXT NOT NULL,
            FanOn INTEGER NOT NULL CHECK (FanOn IN (0,1)),
            Reason TEXT NOT NULL,
            ActionRecommendation TEXT NOT NULL,
            UNIQUE(AirQualityMode, LEDCode, FanOn, Reason, ActionRecommendation)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS AQ_Telemetry (
            ReadingID INTEGER PRIMARY KEY,
            SessionID INTEGER NOT NULL REFERENCES AQ_Session(SessionID),
            SequenceNo INTEGER NOT NULL,
            ReceivedAt INTEGER NOT NULL,
            EntryCount INTEGER NOT NULL,
            ExitCount INTEGER NOT NULL,
            VehicleCount INTEGER,
            EntryBlocked INTEGER NOT NULL,
            ExitBlocked INTEGER NOT NULL,
            PM25 REAL,
            Temperature REAL,
            Humidity REAL,
            ForecastPM25 REAL,
            PMSlope REAL,
            DecisionID INTEGER NOT NULL REFERENCES AQ_Decision(DecisionID),
            QualityNote TEXT NOT NULL,
            UNIQUE(SessionID, SequenceNo)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS AQ_Acknowledgement (
            AcknowledgementID INTEGER PRIMARY KEY,
            ReadingID INTEGER NOT NULL REFERENCES AQ_Telemetry(ReadingID),
            LEDCode TEXT NOT NULL,
            FanOn INTEGER NOT NULL CHECK (FanOn IN (0,1)),
            AcknowledgedAt INTEGER NOT NULL
        )""")
        db.execute("""CREATE INDEX IF NOT EXISTS AQ_AckByReading
                      ON AQ_Acknowledgement(ReadingID, AcknowledgementID)""")
        existing = {r[1] for r in db.execute("PRAGMA table_info(AQ_Telemetry)")}
        for column in ("AutoPWM", "CommandPWM", "ManualPWM"):
            if column not in existing:
                db.execute(f"ALTER TABLE AQ_Telemetry ADD COLUMN {column} INTEGER")
        if legacy:
            for rid, boot, seq, ts, body, reply in db.execute(
                "SELECT id, boot, seq, ts, body, ack FROM AQ_Legacy ORDER BY id"
            ):
                save_reading(db, boot, seq, ts, json.loads(body), rid)
                if reply is not None:
                    ack = json.loads(reply)
                    db.execute(
                        """INSERT INTO AQ_Acknowledgement
                           (ReadingID, LEDCode, FanOn, AcknowledgedAt) VALUES (?, ?, ?, ?)""",
                        (rid, ack["led"], ack["fan"], ack["at"]),
                    )
            db.execute("DROP TABLE AQ_Legacy")


def last_sequence(db, boot):
    # Return the newest sequence already stored for a device boot.
    row = db.execute(
        """SELECT MAX(SequenceNo) FROM AQ_Telemetry JOIN AQ_Session USING(SessionID)
           WHERE DeviceBoot=?""", (boot,)
    ).fetchone()
    return row[0] or 0


def save_acknowledgement(db, boot, seq, now, packet, ack_seconds):
    """Only accept a timely reply matching the stored command."""
    # Insert an acknowledgement only when it matches a recent command.
    db.execute(
        """INSERT INTO AQ_Acknowledgement
           (ReadingID, LEDCode, FanOn, AcknowledgedAt)
           SELECT t.ReadingID, d.LEDCode, t.CommandPWM > 0, ?
           FROM AQ_Telemetry t JOIN AQ_Session s USING(SessionID)
           JOIN AQ_Decision d USING(DecisionID)
           WHERE s.DeviceBoot=? AND t.SequenceNo=? AND t.ReceivedAt>=?
             AND d.LEDCode=? AND (t.CommandPWM > 0)=? AND t.CommandPWM=?""",
        (now, boot, seq, now - ack_seconds, packet["led"], packet["fan"], packet["pwm"]),
    )


def records(db, limit):
    """Newest readings first, with only the latest matching reply per reading."""
    # Join readings with their decisions and newest acknowledgement.
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row

    cursor.execute("""
        SELECT EntryCount AS "in", ExitCount AS "out", PM25 AS pm25,
               Temperature AS temperature, Humidity AS humidity,
               EntryBlocked AS entry_blocked, ExitBlocked AS exit_blocked,
               AirQualityMode AS mode, d.LEDCode AS led,
               Reason AS reason, ActionRecommendation AS pic, QualityNote AS quality,
               d.FanOn AS auto_fan, AutoPWM AS auto_pwm, CommandPWM AS pwm, ManualPWM AS manual_pwm, PMSlope AS slope, ForecastPM25 AS forecast,
               ReceivedAt AS ts, VehicleCount AS cars,
               a.LEDCode AS ack_led, a.FanOn AS ack_fan, a.AcknowledgedAt AS ack_at
        FROM AQ_Telemetry t JOIN AQ_Decision d USING(DecisionID)
        LEFT JOIN AQ_Acknowledgement a ON a.AcknowledgementID = (
            SELECT MAX(AcknowledgementID) FROM AQ_Acknowledgement
            WHERE ReadingID=t.ReadingID
        )
        ORDER BY t.ReadingID DESC LIMIT ?
    """, (limit,))
    rows = []
    for record in cursor:
        row = dict(record)
        row["auto_fan"] = bool(row["auto_fan"])
        row["fan"] = row["auto_fan"] if row["pwm"] is None else row["pwm"] > 0
        led, fan, at = row.pop("ack_led"), row.pop("ack_fan"), row.pop("ack_at")
        row["ack"] = None if at is None else dict(led=led, fan=bool(fan), at=at)
        if row["ack"] is not None and row["pwm"] is not None:
            row["ack"]["pwm"] = row["pwm"]
        rows.append(row)
    return rows
