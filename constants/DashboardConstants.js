// Use a literal object so the installer can compare shared settings without Node.js.
const settings = {
  "pm25": {"moderate": 50, "severe": 150},
  "forecast_seconds": 30,
  "max_gap_seconds": 12,
  "stale_seconds": 15,
  "log_rows": 20,
  "poll_ms": 2500,
  "timeout_ms": 4500,
  "pwm_levels": [0, 102, 179, 255],
  "outputs": {
    "X": {"lamp": "off", "blink": false},
    "G": {"lamp": "green", "blink": false},
    "g": {"lamp": "green", "blink": true},
    "Y": {"lamp": "yellow", "blink": false},
    "y": {"lamp": "yellow", "blink": true},
    "R": {"lamp": "red", "blink": false},
    "r": {"lamp": "red", "blink": true}
  }
};
