#include <Arduino.h>
#include <math.h>
#include <DHT.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <PubSubClient.h>
#include <atomic>
#include <time.h>
#include "secrets.h"
#include "../constants/FirmwareConstants.h"

DHT climate(DHT_PIN, DHT11);
const int lamps[] = {RED_PIN, YELLOW_PIN, GREEN_PIN};

struct Gate {
  int pin;
  const char* name;
  bool blocked = false, candidate = false, warned = false;
  uint32_t changed = 0, since = 0, count = 0;

  Gate(int gpio, const char* label) : pin(gpio), name(label) {}

  // Configure the gate input and establish its initial state.
  void initializeGateInput() {
    pinMode(pin, INPUT);
    candidate = blocked = digitalRead(pin) == LOW;
    changed = since = millis();
  }

  // Debounce the gate and count confirmed obstructions.
  void pollGateInput(uint32_t now) {
    bool detected = digitalRead(pin) == LOW;

    if (detected != candidate) {
      candidate = detected;
      changed = now;
    }

    if (candidate != blocked && now - changed >= DEBOUNCE_MS) {
      blocked = candidate;
      warned = false;
      if (blocked) {
        ++count;
        since = now;
      }
      Serial.printf("%s %s count=%lu\n", name, blocked ? "BLOCKED" : "CLEAR", (unsigned long)count);
    }

    if (blocked && !warned && now - since >= OBSTRUCTION_MS) {
      warned = true;
      Serial.printf("%s blocked. Check obstruction or alignment.\n", name);
    }
  }
};
Gate entry(ENTRY_PIN, "IN"), leaveGate(EXIT_PIN, "OUT");

uint32_t lastGood = 0;
bool validPM = false;
uint16_t pmValue = 0;
// Temporary correction for the PM2.5 sensor's high bias in clear air.
// Adjust this factor after comparing the sensor with a trusted reference.
constexpr float PM25_CORRECTION_FACTOR = 0.4f;

// Resynchronize by one byte after a bad Plantower frame.
void processPmSensorByte(uint8_t value) {
  static uint8_t buf[32];
  static unsigned n = 0;
  buf[n++] = value;
  if (n < 32) return;

  unsigned sum = 0;
  for (int i = 0; i < 30; i++) sum += buf[i];

  if (buf[0] == 0x42 && buf[1] == 0x4d && buf[2] == 0 && buf[3] == 28 &&
      sum == ((buf[30] << 8) | buf[31])) {
    pmValue = (buf[12] << 8) | buf[13];
    validPM = (buf[29] == 0);
    lastGood = millis();
    n = 0;
  } else {
    memmove(buf, buf + 1, 31);
    n = 31;
  }
}

WiFiClientSecure tls;
PubSubClient mqtt(tls);
char bootId[20], packet[384], ack[160];
uint32_t seq = 0, sentAt = 0;
bool pending = false;

// Atomically transfer lamp index, 8-bit PWM and the low 20 bits of millis().
constexpr uint32_t TIME_MASK = 0xFFFFFU;
static_assert(STALE_MS < TIME_MASK / 2, "Stale timeout exceeds clock range");
constexpr uint32_t INDEX_MASK = 15U;
constexpr unsigned COMMAND_COUNT = sizeof(commands) / sizeof(commands[0]);
static_assert(COMMAND_COUNT <= INDEX_MASK, "Command index must fit in four bits");
std::atomic<uint32_t> applied{0};
uint32_t awaitingWrite = 0;

std::atomic<uint32_t> output{0};
portMUX_TYPE guard = portMUX_INITIALIZER_UNLOCKED;

struct Reading {
  uint32_t arrivals, departures;
  bool blockedIn, blockedOut, uncertain;
  int pm;
  float temp, rh;
} latest = {0, 0, false, false, false, -1, NAN, NAN};

// Pipeline: sensor inputs -> hardware task -> MQTT telemetry; MQTT commands -> outputs.
void runHardwareTask(void*) {
  // Read sensors and apply the latest command on the hardware task.
  uint32_t dhtAt = 0;
  float h = NAN, t = NAN;
  for (;;) {
    while (Serial2.available() > 0) processPmSensorByte(Serial2.read());
    uint32_t now = millis();
    entry.pollGateInput(now);
    leaveGate.pollGateInput(now);

    if (now - dhtAt >= CLIMATE_INTERVAL_MS) {
      dhtAt = now;
      h = climate.readHumidity();
      t = climate.readTemperature()-10;

      if (!isfinite(h) || !isfinite(t) || h < HUMIDITY_MIN || h > HUMIDITY_MAX ||
          t < TEMPERATURE_MIN || t > TEMPERATURE_MAX) h = t = NAN;
    }

    if (now - lastGood >= PM_TIMEOUT_MS) validPM = false;
    int particleReading = (validPM && now >= PM_WARMUP_MS)
                              ? static_cast<int>(pmValue * PM25_CORRECTION_FACTOR + 0.5f)
                              : -1;
    Reading next = {entry.count,
                    leaveGate.count,
                    entry.blocked,
                    leaveGate.blocked,
                    leaveGate.count > entry.count,
                    particleReading,
                    t,
                    h};

    portENTER_CRITICAL(&guard);
    latest = next;
    portEXIT_CRITICAL(&guard);

    uint32_t word = output.load();
    now = millis();
    unsigned index = word & INDEX_MASK;
    const Command* active = index ? &commands[index - 1] : nullptr;
    unsigned duty = (word >> 4) & 255U;
    if (active && (((now - (word >> 12)) & TIME_MASK) >= STALE_MS ||
                   (next.pm < 0 && (active->lamp >= 0 || duty)))) {
      output.compare_exchange_strong(word, 0);
      word = 0;
      active = nullptr;
    }

    analogWrite(FAN_PIN, active ? duty : 0);
    bool lit = active && (!active->blink || (now / BLINK_HALF_PERIOD_MS) % 2 == 0);
    for (int pin : lamps)
      digitalWrite(pin, lit && pin == active->lamp ? HIGH : LOW);
    applied.store(word);
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

void handleMqttCommand(char* topic, byte* buf, unsigned len) {
  // Validate and stage a command received from the MQTT broker.
  if (strcmp(topic, BASE "command") || !pending || millis() - sentAt > COMMAND_MS) return;
  char prefix[50];
  int n = snprintf(prefix, sizeof(prefix), "%s:%lu:M%u:", bootId, (unsigned long)seq, PROTOCOL);
  if (n < 0 || n >= sizeof(prefix) || len < n + 3 || len > n + 5 || memcmp(prefix, buf, n) || buf[n + 1] != ':') return;

  char led = buf[n];
  unsigned index = 0;
  while (index < COMMAND_COUNT && commands[index].code != led) ++index;
  if (index == COMMAND_COUNT) return;
  unsigned duty = 0;
  for (unsigned i = n + 2; i < len; ++i) {
    if (buf[i] < '0' || buf[i] > '9') return;
    duty = duty * 10 + (buf[i] - '0');
  }
  if (duty > 255 || (commands[index].lamp < 0 && duty != 0)) return;
  bool fan = duty > 0;

  pending = false;
  awaitingWrite = ((millis() & TIME_MASK) << 12) | (duty << 4) | (index + 1);
  applied.store(0);
  output.store(awaitingWrite);
  snprintf(ack, sizeof(ack), R"({"boot":"%s","seq":%lu,"led":"%c","fan":%s,"pwm":%u,"matrix":%u})", bootId,
           (unsigned long)seq, led, fan ? "true" : "false", duty, PROTOCOL);
}

void setup() {
  // Initialize pins, sensors, network clients, and the hardware task.
  Serial.begin(115200);

  for (int pin : lamps) {
    pinMode(pin, OUTPUT);
    digitalWrite(pin, LOW);
  }
  pinMode(FAN_PIN, OUTPUT);
  analogWrite(FAN_PIN, 0);

  climate.begin();
  // Plantower PM2.5 sensor uses 9600 baud, 8 data bits, no parity, 1 stop bit.
  Serial2.begin(9600, SERIAL_8N1, PM_RX_PIN, PM_TX_PIN);
  entry.initializeGateInput();
  leaveGate.initializeGateInput();

  if (xTaskCreate(runHardwareTask, "hardware", 4096, nullptr, 2, nullptr) != pdPASS) {
    Serial.println("Hardware task failed");
    while (true) delay(1000);
  }

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_NAME, WIFI_PASS);

  snprintf(bootId, sizeof(bootId), "%08lx%08lx", (unsigned long)esp_random(),
           (unsigned long)esp_random());

  tls.setCACert(CA_CERT);
  mqtt.setBufferSize(512);
  mqtt.setServer(BROKER, MQTT_PORT);
  mqtt.setCallback(handleMqttCommand);
  mqtt.setKeepAlive(KEEPALIVE_SECONDS);

  configTime(0, 0, "time.google.com", "pool.ntp.org");
  Serial.println("Waiting for Wi-Fi and network time");
}

void loop() {
  // Maintain the MQTT connection and publish periodic telemetry.
  delay(10);
  static uint32_t retry = 0;

  if (WiFi.status() != WL_CONNECTED || time(nullptr) < 1735689600) {
    output.store(0);
    pending = false;
    ack[0] = 0;
    if (tls.connected()) tls.stop();
    return;
  }

  if (!mqtt.connected()) {
    output.store(0);
    pending = false;
    ack[0] = 0;
    if (retry && millis() - retry < MQTT_RETRY_MS) return;
    retry = millis();
    if (!mqtt.connect("tunnel-live-v1", "esp32", MQTT_PASS)) {
      Serial.printf("MQTT code %d\n", mqtt.state());
      return;
    }

    if (!mqtt.subscribe(BASE "command", 1)) {
      tls.stop();
      return;
    }
    sentAt = millis() - INTERVAL_MS;
  }

  if (!mqtt.loop()) return;
  if (ack[0] && awaitingWrite && applied.load() == awaitingWrite &&
      output.load() == awaitingWrite && mqtt.publish(BASE "state", ack)) {
    Serial.println(ack);
    ack[0] = 0;
  }

  if (millis() - sentAt < INTERVAL_MS) return;
  Reading s;
  portENTER_CRITICAL(&guard);
  s = latest;
  portEXIT_CRITICAL(&guard);

  char temp[16] = "null", rh[16] = "null", pm[12] = "null";
  if (isfinite(s.temp) && isfinite(s.rh)) {
    snprintf(temp, sizeof(temp), "%.1f", s.temp);
    snprintf(rh, sizeof(rh), "%.1f", s.rh);
  }
  if (s.pm >= 0) snprintf(pm, sizeof(pm), "%d", s.pm);

  sentAt = millis();
  ++seq;
  snprintf(
      packet, sizeof(packet),
      R"({"boot":"%s","seq":%lu,"epoch":%lu,"matrix":%u,"pm25":%s,"temperature":%s,"humidity":%s,"in":%lu,"out":%lu,"entry_blocked":%d,"exit_blocked":%d,"uncertain":%d})",
      bootId, (unsigned long)seq, (unsigned long)time(nullptr), PROTOCOL, pm, temp, rh,
      (unsigned long)s.arrivals, (unsigned long)s.departures, (int)s.blockedIn, (int)s.blockedOut,
      (int)s.uncertain);

  Serial.println(packet);
  pending = mqtt.publish(BASE "telemetry", packet);
  if (!pending) tls.stop();
}
