#pragma once

#define BASE "airquality/zone1/live/"
constexpr unsigned PROTOCOL = 4;
constexpr unsigned INTERVAL_MS = 3000;
constexpr unsigned STALE_MS = 15000;
constexpr unsigned COMMAND_MS = 9000;
constexpr unsigned DEBOUNCE_MS = 40;
constexpr unsigned OBSTRUCTION_MS = 5000;
constexpr unsigned CLIMATE_INTERVAL_MS = 3000;
constexpr unsigned PM_TIMEOUT_MS = 10000;
constexpr unsigned PM_WARMUP_MS = 30000;
constexpr unsigned BLINK_HALF_PERIOD_MS = 500;
constexpr unsigned MQTT_RETRY_MS = 7000;
constexpr unsigned MQTT_PORT = 8883;
constexpr unsigned KEEPALIVE_SECONDS = 20;
constexpr int ENTRY_PIN = 36;
constexpr int EXIT_PIN = 39;
constexpr int DHT_PIN = 32;
constexpr int PM_RX_PIN = 35;
constexpr int PM_TX_PIN = 17;
constexpr int FAN_PIN = 21;
constexpr int RED_PIN = 19;
constexpr int YELLOW_PIN = 22;
constexpr int GREEN_PIN = 23;
constexpr int TEMPERATURE_MIN = 0;
constexpr int TEMPERATURE_MAX = 50;
constexpr int HUMIDITY_MIN = 0;
constexpr int HUMIDITY_MAX = 100;

struct Command { char code; int lamp; bool blink; };
constexpr Command commands[] = {
    {'X', -1, false},
    {'G', GREEN_PIN, false},
    {'g', GREEN_PIN, true},
    {'Y', YELLOW_PIN, false},
    {'y', YELLOW_PIN, true},
    {'r', RED_PIN, true},
    {'R', RED_PIN, false},
};
