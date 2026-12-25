/*
Debugging notes
  Read setup() and loop() first. For a missing PM2.5 reading, follow
  Serial2 -> ingestPM() -> validPM -> latest.pm -> packet -> mqtt.publish().
  For a missing LED response, compare boot and seq in the telemetry and
  acknowledgement lines at 115200 baud. Follow receive() -> output -> hardware().
  The cloud selects the LED and requests relay ON or OFF. The ESP32 checks each
  command and drives the LEDs and relay in a separate hardware task.
  Start with both gates clear and the tunnel empty. Reset with EN after
  clearing the tunnel if the occupancy estimate becomes unreliable.
*/

#include <Arduino.h>  // GPIO, Serial, millis and ESP32 task support
#include <driver/gpio.h>  // Preload GPIO21 HIGH before enabling the relay output.
#include <math.h>     // NAN and isfinite
#include <DHT.h>      // DHT11 driver

/*
Device      | GPIO Pin | Breadboard input
IR entrance | 36 (VP)  | J17 (HW-201 OUT)
IR exit     | 39 (VN)  | J16 (HW-201 OUT)
DHT11       | 32       | J13
PM 2.5      | 35       | J14 (TXD signal)
DC Fan      | 21       | A14 (active-LOW relay input)
LED Red     | 19       | A12
LED Yellow  | 22       | A17
LED Green   | 23       | A18
*/

// DHT11 and LEDs ------------------------------------------------------
DHT climate(32, DHT11);            // DHT11 on GPIO32.
const int lamps[] = {19, 22, 23};  // Red, yellow and green, in that order.

// IR sensors ----------------------------------------------------------
// Track one HW-201 sensor per Gate. Both modules use active-LOW signals.
struct Gate {
  int pin;           // GPIO connected to the HW-201 OUT pin.
  const char* name;  // IN or OUT label for the Serial Monitor.
  bool blocked = false, candidate = false,
       warned = false;  // Confirmed state, proposed state and obstruction warning.
  uint32_t changed = 0, since = 0,
           count = 0;  // Last signal change, obstruction start and passage count.

  // Associate this gate with its GPIO and diagnostic label.
  Gate(int gpio, const char* label) : pin(gpio), name(label) {}

  // Read the initial state without counting a vehicle already in front of the sensor.
  void begin() {
    pinMode(pin, INPUT);  // GPIO36 and GPIO39 have no internal pull-up resistors.
    candidate = blocked = digitalRead(pin) == LOW;
    changed = since = millis();
  }

  // Check for a passage. now is the current uptime in milliseconds.
  void poll(uint32_t now) {
    bool detected = digitalRead(pin) == LOW;  // LOW indicates a detected object.

    // Restart the debounce timer whenever the proposed state changes.
    if (detected != candidate) {
      candidate = detected;
      changed = now;
    }

    // Accept a transition only after the signal remains stable for 40 ms.
    if (candidate != blocked && now - changed >= 40) {
      blocked = candidate;
      warned = false;
      if (blocked) {
        ++count;
        since = now;
      }  // Count once per obstruction.
      Serial.printf("%s %s count=%lu\n", name, blocked ? "BLOCKED" : "CLEAR", (unsigned long)count);
    }

    // Report a continuous obstruction once after 5 seconds.
    if (blocked && !warned && now - since >= 5000) {
      warned = true;
      Serial.printf("%s blocked for 5s. Check obstruction or alignment.\n", name);
    }
  }
};
Gate entry(36, "IN"), leaveGate(39, "OUT");  // Independent entrance and exit counters.

// Particle sensor -----------------------------------------------------
// lastGood records the last checksum-valid frame time. frames counts these frames.
uint32_t lastGood = 0, frames = 0;
bool validPM = false;  // True while a recent frame reports no sensor error.
uint16_t pmValue = 0;  // Atmospheric PM2.5 concentration in µg/m³.

// Receive one byte from Serial2 and reconstruct a 32-byte Plantower frame.
void ingestPM(uint8_t value) {
  static uint8_t buf[32];  // Retain partial frames between calls.
  static unsigned n = 0;   // Number of buffered bytes.
  buf[n++] = value;
  if (n < 32) return;  // Wait for the complete frame.

  // Sum the first 30 bytes. The last two bytes contain the transmitted checksum.
  unsigned sum = 0;  // Running checksum. The loop index i selects each payload byte.
  for (int i = 0; i < 30; i++) sum += buf[i];

  // Verify the frame header, data length and checksum.
  if (buf[0] == 0x42 && buf[1] == 0x4d && buf[2] == 0 && buf[3] == 28 &&
      sum == ((buf[30] << 8) | buf[31])) {
    pmValue = (buf[12] << 8) | buf[13];  // Combine the two atmospheric PM2.5 bytes.
    validPM = (buf[29] == 0);            // Check the sensor error code.
    lastGood = millis();
    ++frames;
    n = 0;  // Start a new frame.
  } else {
    // Discard one byte and retain the other 31 to search for the next frame boundary.
    memmove(buf, buf + 1, 31);
    n = 31;
  }
}

// Network and shared data ---------------------------------------------
#include <WiFi.h>              // Wi-Fi connection
#include <WiFiClientSecure.h>  // TLS transport
#include <PubSubClient.h>      // MQTT client
#include <atomic>              // Command shared between tasks
#include <time.h>              // Network clock
#include "secrets.h"           // WIFI_NAME, WIFI_PASS, BROKER, MQTT_PASS, CA_CERT

#define BASE "airquality/zone1/live/"  // Prefix for telemetry, command and state topics.
WiFiClientSecure tls;                  // Encrypted connection to Mosquitto.
PubSubClient mqtt(tls);                // MQTT client using TLS.
char bootId[20], packet[384],
    ack[160];                  // Boot identifier, telemetry JSON and acknowledgement JSON.
uint32_t seq = 0, sentAt = 0;  // Latest sample number and publication attempt time.
bool pending = false;          // Awaiting a reply to the latest published sample.

constexpr gpio_num_t RELAY_PIN = GPIO_NUM_21;  // A14 connects to IN1.
std::atomic<uint32_t> applied{0};  // Hardware task confirms the GPIO write.
uint32_t awaitingWrite = 0;  // Match the acknowledgement to the last command.

// Store the command time and output settings in one atomic value.
// Bits 0 and 1 select the LED. Bit 2 enables blinking. Bit 3 activates the relay. The remaining bits
// store the acceptance time in milliseconds rounded down to a multiple of 16.
std::atomic<uint32_t> output{0};
portMUX_TYPE guard = portMUX_INITIALIZER_UNLOCKED;  // Protects the shared sensor snapshot.

// The hardware task writes latest. The MQTT loop copies it before formatting JSON.
struct Reading {
  uint32_t arrivals, departures;          // Cumulative counts since startup.
  bool blockedIn, blockedOut, uncertain;  // Gate states and occupancy reliability flag.
  int pm;                                 // Use -1 when PM2.5 is unavailable.
  float temp, rh;                         // Temperature in °C and relative humidity in percent.
} latest = {0, 0, false, false, false, -1, NAN, NAN};

// Hardware task -------------------------------------------------------
// Read the sensors and drive the outputs even while the main loop reconnects.
void hardware(void*) {
  uint32_t dhtAt = 0;      // Last DHT11 read attempt in milliseconds.
  float h = NAN, t = NAN;  // Hold humidity (%) and temperature (°C) between attempts.
  bool suspect =
      entry.blocked ||
      leaveGate.blocked;  // An occupied gate at startup makes the initial count uncertain.
  for (;;) {
    // Process all waiting UART bytes before checking the two IR gates.
    while (Serial2.available() > 0) ingestPM(Serial2.read());
    uint32_t now = millis();  // One uptime timestamp for both gates and the climate sensor.
    entry.poll(now);
    leaveGate.poll(now);

    // Keep the count flagged until reset if exits exceed entries or either gate
    // remains blocked for 5 seconds. The cloud can still use the PM2.5 trend.
    if (leaveGate.count > entry.count || entry.warned || leaveGate.warned) suspect = true;

    // Read both DHT11 measurements every 3 seconds.
    if (now - dhtAt >= 3000) {
      dhtAt = now;
      h = climate.readHumidity();
      t = climate.readTemperature();

      // Discard the pair if either reading is missing or outside the accepted range.
      if (!isfinite(h) || !isfinite(t) || h <= 0 || h > 100 || t < 0 || t > 50) h = t = NAN;
    }

    // Reject readings after 10 seconds without a valid frame. Allow 30 seconds
    // from startup for the particle sensor to warm up.
    if (now - lastGood >= 10000) validPM = false;
    int particleReading = (validPM && now >= 30000) ? pmValue : -1;
    // next holds one complete sample. particleReading is -1 during warm-up or data loss.
    Reading next = {entry.count,
                    leaveGate.count,
                    entry.blocked,
                    leaveGate.blocked,
                    suspect,
                    particleReading,
                    t,
                    h};

    // Copy the entire reading so loop() cannot see a partially updated sample.
    portENTER_CRITICAL(&guard);
    latest = next;
    portEXIT_CRITICAL(&guard);

    // Read the latest command. Clear the lowest four bits to recover its timestamp.
    uint32_t word = output.load();  // Local copy of the LED selection and command time.
    if (millis() - (word & ~15U) >= 15000 || (next.pm < 0 && (word & 15U))) {
      // Clear the expired or unusable command only if receive() has not replaced it.
      output.compare_exchange_strong(word, 0);
      word = 0;
    }

    // The relay stays steady even when the green LED blinks.
    if (gpio_set_level(RELAY_PIN, (word & 8U) ? 1 : 0) != ESP_OK) {
      gpio_set_level(RELAY_PIN, 0);
      output.store(0);
      word = 0;
    }

    // Flash the selected LED at 1 Hz when bit 2 is set.
    // lit gates the blink phase. The lamp index i maps to red, yellow and green.
    const bool lit = !(word & 4U) || (millis() / 500U) % 2U == 0;
    for (int i = 0; i < 3; i++)
      digitalWrite(lamps[i], lit && (word & 3U) == (unsigned)i + 1 ? HIGH : LOW);
    applied.store(word);  // Confirm the output write, not motor rotation.
    vTaskDelay(pdMS_TO_TICKS(10));  // Wait approximately 10 ms between passes.
  }
}

// MQTT commands and acknowledgements ----------------------------------
// Process an MQTT command. buf contains len bytes and may lack a terminating zero.
void receive(char* topic, byte* buf, unsigned len) {
  // Require the command topic, a pending sample and a response within 9 seconds.
  if (strcmp(topic, BASE "command") || len > 80 || !pending || millis() - sentAt > 9000) return;
  // msg is the incoming command. prefix is the expected boot and sequence header.
  char msg[81] = {}, prefix[50];  // Reserve space for the terminating zero.
  memcpy(msg, buf, len);

  // M3 identifies this protocol. Only accept a reply to the latest sample.F
  // Example "0123456789abcdef:17:M3:g:1" requests blinking green and the fan ON.
  // n is the prefix length. The LED code, a colon and a relay digit follow it.
  int n = snprintf(prefix, sizeof(prefix), "%s:%lu:M3:", bootId, (unsigned long)seq);
  if (len != n + 3 || memcmp(prefix, msg, n) || msg[n + 1] != ':') return;
  char led = msg[n];        // Uppercase steady, lowercase green blinks.
  char relay = msg[n + 2];  // Exactly one ASCII digit, 0 or 1.
  if (!led || !strchr("GgYRX", led) || (relay != '0' && relay != '1')) return;
  bool fan = relay == '1';
  if (fan != (led == 'g' || led == 'Y' || led == 'R')) return;
  pending = false;

  // G, Y and R indicate steady lamps. Lowercase requests blinking. X turns all off.
  // bits uses 1 for red, 2 for yellow, 3 for green and 0 for off.
  uint32_t bits = led == 'R' ? 1 : led == 'Y' ? 2 : led == 'X' ? 0 : 3;
  if (led == 'g') bits |= 4;
  if (fan) bits |= 8;
  awaitingWrite = (millis() & ~15U) | bits;
  applied.store(0);
  output.store(awaitingWrite);
  snprintf(ack, sizeof(ack), R"({"boot":"%s","seq":%lu,"led":"%c","fan":%s,"matrix":3})", bootId,
           (unsigned long)seq, led, fan ? "true" : "false");
}

// Initialization ------------------------------------------------------
// Initialize the outputs, sensors, hardware task and secure network connection.
void setup() {
  Serial.begin(115200);

  // Start OFF before initializing the network. Hardware must also hold IN high during reset.
  if (gpio_set_level(RELAY_PIN, 0) != ESP_OK ||
      gpio_set_direction(RELAY_PIN, GPIO_MODE_OUTPUT) != ESP_OK) {
    Serial.println("Relay initialization failed");
    while (true) delay(1000);
  }
  for (int pin : lamps) {
    pinMode(pin, OUTPUT);
    digitalWrite(pin, LOW);
  }

  // Start the DHT11 and receive Plantower frames at 9600 baud on GPIO35.
  // Leave UART TX on GPIO17 unconnected.
  climate.begin();
  Serial2.begin(9600, SERIAL_8N1, 35, 17);
  entry.begin();
  leaveGate.begin();

  // Create the hardware task with a 4096-byte stack and priority 2.
  // Stop initialization if sensor monitoring cannot start.
  if (xTaskCreate(hardware, "hardware", 4096, nullptr, 2, nullptr) != pdPASS) {
    Serial.println("Hardware task failed");
    while (true) delay(1000);
  }

  // Connect to the hotspot and enable automatic Wi-Fi reconnection.
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_NAME, WIFI_PASS);

  // Generate a new identifier so replies from a previous boot cannot match.
  snprintf(bootId, sizeof(bootId), "%08lx%08lx", (unsigned long)esp_random(),
           (unsigned long)esp_random());

  // Trust the broker certificate authority and register receive() for MQTT commands.
  tls.setCACert(CA_CERT);
  mqtt.setBufferSize(512);
  mqtt.setServer(BROKER, 8883);
  mqtt.setCallback(receive);
  mqtt.setKeepAlive(20);

  // Synchronize the clock for TLS verification and telemetry timestamps.
  configTime(0, 0, "time.google.com", "pool.ntp.org");
  Serial.println("Waiting for Wi-Fi and network time");
}

// Network connection and telemetry ------------------------------------
// Maintain the MQTT session, acknowledge commands and publish sensor readings.
void loop() {
  delay(10);
  static uint32_t retry = 0;  // Time of the last MQTT connection attempt.

  // Wait for Wi-Fi and a plausible clock value. Clear outputs and outstanding
  // messages if either prerequisite is missing.
  if (WiFi.status() != WL_CONNECTED || time(nullptr) < 1735689600) {
    output.store(0);
    pending = false;
    ack[0] = 0;
    if (tls.connected()) tls.stop();
    return;
  }

  // Clear the last command on disconnect. Space MQTT connection attempts 7 seconds apart.
  if (!mqtt.connected()) {
    output.store(0);
    pending = false;
    ack[0] = 0;
    if (retry && millis() - retry < 7000) return;
    retry = millis();
    if (!mqtt.connect("tunnel-live-v1", "esp32", MQTT_PASS)) {
      Serial.printf("MQTT code %d\n", mqtt.state());
      return;
    }

    // Subscribe at QoS 1. Close the connection if the subscription request fails.
    if (!mqtt.subscribe(BASE "command", 1)) {
      tls.stop();
      return;
    }
    sentAt = millis() - 5000;  // Schedule the first report immediately.
  }

  // Process incoming messages. receive() prepares the acknowledgement.
  if (!mqtt.loop()) return;
  // Keep the acknowledgement buffered until publication succeeds or the session ends.
  if (ack[0] && awaitingWrite && applied.load() == awaitingWrite &&
      output.load() == awaitingWrite && mqtt.publish(BASE "state", ack)) {
    Serial.println(ack);
    ack[0] = 0;
  }

  // Publish a fresh sensor snapshot every 5 seconds.
  if (millis() - sentAt < 5000) return;
  Reading s;  // Private copy of latest, safe to format after releasing the lock.
  portENTER_CRITICAL(&guard);
  s = latest;
  portEXIT_CRITICAL(&guard);

  // Default missing readings to JSON null and format valid DHT11 readings to one decimal place.
  // temp, rh and pm hold printable JSON numbers or the unquoted null token.
  char temp[16] = "null", rh[16] = "null", pm[12] = "null";
  if (isfinite(s.temp) && isfinite(s.rh)) {
    snprintf(temp, sizeof(temp), "%.1f", s.temp);
    snprintf(rh, sizeof(rh), "%.1f", s.rh);
  }
  if (s.pm >= 0) snprintf(pm, sizeof(pm), "%d", s.pm);  // Keep unavailable PM2.5 as JSON null.

  // Assign a sequence number to this sample. sentAt uses uptime in milliseconds,
  // whereas epoch in the payload uses Unix time in seconds.
  sentAt = millis();
  ++seq;
  snprintf(
      packet, sizeof(packet),
      R"({"boot":"%s","seq":%lu,"epoch":%lu,"matrix":3,"pm25":%s,"temperature":%s,"humidity":%s,"in":%lu,"out":%lu,"entry_blocked":%d,"exit_blocked":%d,"uncertain":%d})",
      bootId, (unsigned long)seq, (unsigned long)time(nullptr), pm, temp, rh,
      (unsigned long)s.arrivals, (unsigned long)s.departures, (int)s.blockedIn, (int)s.blockedOut,
      (int)s.uncertain);

  // Print the outgoing JSON and await a command only if publication succeeds.
  Serial.println(packet);
  pending = mqtt.publish(BASE "telemetry", packet);
  if (!pending) tls.stop();  // Reconnect after a failed publication.
}
