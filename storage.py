"""Persistent measurements and static lookups for the tunnel dashboard."""

import sqlite3
from datetime import timedelta, timezone

from constants.BackendConstants import ASSESSMENTS, DATABASE, OUTPUTS, PWM_LEVELS

COMMANDS = tuple((output["code"], pwm) for state, output in OUTPUTS.items()
                 for pwm in PWM_LEVELS if state != "unavailable" or pwm == 0)
ASSESSMENT_IDS = {name: i for i, name in enumerate(ASSESSMENTS.values(), 1)}
DECISION_IDS = {pair: i for i, pair in enumerate(COMMANDS, 1)}


def initialize(db):
    """Seed once and verify stable IDs on subsequent starts."""
    if any((v["code"], v["pwm"]) not in DECISION_IDS for v in OUTPUTS.values()):
        raise ValueError("Configured output missing from AQ_Decision")
    db.execute("PRAGMA foreign_keys = ON")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS AQ_Assessment (
            AssessmentID INTEGER PRIMARY KEY,
            AirQualityAssessment TEXT NOT NULL UNIQUE
        )""")
        db.execute(f"""CREATE TABLE IF NOT EXISTS AQ_Decision (
            DecisionID INTEGER PRIMARY KEY,
            LEDCode TEXT NOT NULL CHECK(LEDCode IN {tuple(o['code'] for o in OUTPUTS.values())}),
            PWMValue INTEGER NOT NULL CHECK(PWMValue IN {PWM_LEVELS}),
            CHECK(LEDCode != '{OUTPUTS["unavailable"]["code"]}'  OR PWMValue = 0),
            UNIQUE(LEDCode, PWMValue)
        )""")
        db.execute("""CREATE TABLE IF NOT EXISTS AQ_Telemetry (
            ReceivedAt TEXT PRIMARY KEY NOT NULL,
            VehicleCount INTEGER CHECK(VehicleCount >= 0),
            PM25 REAL,
            Temperature REAL,
            Humidity REAL,
            ForecastPM25 REAL,
            PMSlope REAL,
            AssessmentID INTEGER NOT NULL REFERENCES AQ_Assessment(AssessmentID),
            AssessmentEvidence TEXT NOT NULL,
            DecisionID INTEGER NOT NULL REFERENCES AQ_Decision(DecisionID),
            PWMIssuer TEXT NOT NULL CHECK(PWMIssuer IN ('AUTO','MANUAL'))
        ) WITHOUT ROWID""")
        assessments = list(enumerate(ASSESSMENTS.values(), 1))
        commands = [(i, *pair) for i, pair in enumerate(COMMANDS, 1)]
        db.executemany("INSERT OR IGNORE INTO AQ_Assessment VALUES (?,?)", assessments)
        db.executemany("INSERT OR IGNORE INTO AQ_Decision VALUES (?,?,?)", commands)
        if (db.execute("SELECT * FROM AQ_Assessment ORDER BY AssessmentID").fetchall() != assessments
                or db.execute("SELECT * FROM AQ_Decision ORDER BY DecisionID").fetchall() != commands):
            raise RuntimeError("Unexpected lookup values. Check database before starting.")
        records(db, 0)


def save_reading(db, received, row):
    """Use the next free microsecond if two receipts have the same UTC time."""
    if received.utcoffset() is None:
        raise ValueError("Receipt timestamp must include a timezone")
    received = received.astimezone(timezone.utc)
    while True:
        stamp = received.isoformat(timespec="microseconds").replace("+00:00", "Z")
        result = db.execute("""
            INSERT INTO AQ_Telemetry
            (ReceivedAt, VehicleCount, PM25, Temperature, Humidity, ForecastPM25,
             PMSlope, AssessmentID, AssessmentEvidence, DecisionID, PWMIssuer)
            VALUES (?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(ReceivedAt) DO NOTHING
        """, (stamp, row["cars"], row["pm25"], row["temperature"], row["humidity"],
              row["forecast"], row["slope"], ASSESSMENT_IDS[row["mode"]], row["reason"],
              DECISION_IDS[row["led"], row["command_pwm"]], row["issuer"]))
        if result.rowcount:
            return stamp
        received += timedelta(microseconds=1)


def records(db, limit):
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    cursor.execute("""
        SELECT ReceivedAt AS received_at, VehicleCount AS cars, PM25 AS pm25,
               Temperature AS temperature, Humidity AS humidity, ForecastPM25 AS forecast,
               PMSlope AS slope, AirQualityAssessment AS mode, AssessmentEvidence AS reason,
               LEDCode AS led, PWMValue AS pwm, PWMIssuer AS issuer
        FROM AQ_Telemetry JOIN AQ_Assessment USING(AssessmentID)
        JOIN AQ_Decision USING(DecisionID)
        ORDER BY ReceivedAt DESC LIMIT ?
    """, (limit,))
    return [dict(row) for row in cursor]


if __name__ == "__main__":
    with sqlite3.connect(DATABASE) as connection:
        initialize(connection)
    print(f"{DATABASE} ready with {len(ASSESSMENTS)} assessments and {len(COMMANDS)} commands.")
