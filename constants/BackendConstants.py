"""Python controller, server and database settings."""

DATABASE = "airquality_utc.db"
SERVER = dict(http_port=8000, mqtt_port=1883, keepalive_seconds=30)
DASHBOARD = dict(history_rows=200, export_rows=28800)
TELEMETRY = dict(protocol=4, topic_prefix="airquality/zone1/live/",
                 interval_seconds=3, stale_seconds=15, ack_seconds=12,
                 clock_skew_seconds=10, max_packet_bytes=768)
SENSORS = dict(temperature=(0, 50), humidity=(0, 100), pm25=(0, 65535))

PM25 = dict(moderate=50, severe=150, release=40)
TRAFFIC = dict(start_cars=3, busy_cars=5, full_cars=8, release_cars=2)
CLEAR_SECONDS = 20
HIGH_HUMIDITY = 80
CLIMATE = dict(warm_c=34, hot_c=38, alert_c=40, dry_percent=35)
TREND = dict(window_seconds=60, max_gap_seconds=12, min_samples=6,
             min_span_seconds=25, forecast_seconds=30)

OFF, LOW, MEDIUM, HIGH = PWM_LEVELS = (0, 102, 179, 255)
# Order determines the command lookup IDs.
OUTPUTS = {
    "unavailable": dict(code="X", pwm=OFF),
    "normal": dict(code="G", pwm=OFF),
    "preventive": dict(code="g", pwm=LOW),
    "moderate": dict(code="Y", pwm=MEDIUM),
    "humid": dict(code="y", pwm=OFF),
    "severe": dict(code="R", pwm=HIGH),
    "anomaly": dict(code="r", pwm=OFF),
}

# Stable keys for the controller. Insertion order defines assessment IDs.
ASSESSMENTS = {
    "normal": "Normal / idle",
    "forecast": "Preventive — forecast",
    "traffic": "Preventive — traffic",
    "warm": "Elevated temperature",
    "warm_dry": "Elevated temperature — Hot and dry",
    "humid": "High humidity",
    "moderate": "Unhealthy for Sensitive Groups",
    "moderate_humid": "Unhealthy for Sensitive Groups — high humidity",
    "moderate_dry": "Unhealthy for Sensitive Groups — Hot and dry",
    "severe": "Unhealthy",
    "severe_dry": "Unhealthy — Hot and dry",
    "recovery": "Recovery",
    "recovery_humid": "Recovery — high humidity",
    "unavailable": "Unavailable",
}
