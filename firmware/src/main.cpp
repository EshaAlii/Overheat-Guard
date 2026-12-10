// Pet / empty-apartment overheat guard (team T12) - ESP32 firmware.
//
//   BMP280 --I2C--> ESP32 --> local alarm (buzzer + OLED + LEDs; works with no network)
//                       |
//                       +--Wi-Fi--> HTTP(S) POST /ingest (HMAC-SHA256 signed JSON) --> Flask server
//                       |
//                       +--LittleFS queue: readings that could not be sent are replayed in order.
//
// Behaviour
//   - Sample every 2 s. Alarm (DANGER) turns ON at temp >= threshold and OFF below threshold - 2 C.
//   - Crossing the threshold beeps the buzzer for ~6 s (BUZZ_BURST_MS), then it stops; the red LED and
//     OLED "DANGER!" stay on, and the server sends a phone push (ntfy).
//   - LEDs: green = NORMAL, yellow = WARNING (within 2 C of the limit), red + buzzer = DANGER.
//   - Every 3 s (and immediately when the alarm changes) send one signed reading. The server's signed
//     reply carries the user-set threshold, so a change on the dashboard shows on the OLED within ~3 s.
//   - BUTTON_1 silences the buzzer during that beep. The alarm itself keeps running.
//   - Secrets (Wi-Fi password, device secret) live in NVS flash, typed once over Serial. Never in code.
//
// Serial: at startup type PROVISION or FORGET within 3 s. While running: HELP STATUS OFFSET <c> PROVISION FORGET
// PROVISION, FORGET and OFFSET only work when BUTTON_1 is held while the board powers on.

#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <LittleFS.h>
#include <Preferences.h>
#include <Wire.h>
#include <Adafruit_BMP280.h>
#include <ArduinoJson.h>
#include <esp_task_wdt.h>
#include <time.h>
#include "mbedtls/md.h"
#include "mbedtls/base64.h"
#include "iot_common.h"
#include "iot_display.h"
#include "iot_provision.h"
#if __has_include("server_ca.h")
#include "server_ca.h"            // optional: pins the HTTPS server's CA (see server_ca.h.example)
#define HAVE_SERVER_CA 1
#endif

#define FW_VERSION "0.4.0"
#define TEAM_ID "T12"

// ---------------- Tunables ----------------
constexpr uint32_t SAMPLE_MS      = 2000;      // sensor read + alarm decision (OLED refresh rate)
constexpr uint32_t SEND_MS        = 3000;      // one signed reading to the server; its reply carries the threshold, so a dashboard change reaches the OLED within this
constexpr uint32_t QUEUE_EVERY_MS = 10000;     // while offline, buffer at most one reading per this (keeps ~12 h of history)
constexpr float    THRESH_DEFAULT = 30.0f;     // deg C, until the server tells us otherwise
constexpr float    THRESH_MIN     = 15.0f;
constexpr float    THRESH_MAX     = 50.0f;
constexpr float    HYST_C         = 2.0f;      // alarm clears this far below the threshold
constexpr uint32_t MUTE_MS        = 10UL * 60UL * 1000UL;
constexpr uint32_t BUZZ_BURST_MS  = 6000;      // buzzer beeps this long when the threshold is crossed, then stops
                                               // (red LED + OLED "DANGER!" stay on; the phone push is the lasting alert)
constexpr uint32_t WIFI_RETRY_MS  = 20000;
constexpr uint32_t WIFI_REBOOT_MS = 6UL * 60UL * 60UL * 1000UL;  // last-resort recovery if Wi-Fi never returns; long enough that routine outages keep the clock and are backfilled from the queue
constexpr uint32_t HTTP_TIMEOUT_MS = 4000;
constexpr uint32_t SERVER_OK_WINDOW_MS = 60000;            // "Srv ok" on the OLED if a POST succeeded recently
constexpr size_t   QUEUE_MAX_BYTES = 1000000;              // ~12 h of readings at 10 s (about 230 B each)
constexpr uint32_t SEQ_BLOCK      = 50;        // sequence numbers reserved in NVS per flash write
constexpr const char* QUEUE_PATH  = "/queue.jsonl";
constexpr const char* NVS_NS      = "guard";
constexpr uint8_t  BUZZER_CH      = 0;         // LEDC channel for the passive buzzer
constexpr uint16_t BUZZER_HZ      = 2000;

// ---------------- State ----------------
struct Config { String ssid, pass, url, dev, key; } cfg;
Preferences prefs;
Adafruit_BMP280 bmp(&Wire);
bool bmpOk = false, displayOk = false;
bool privilegedConsoleUnlocked = false;   // true only if BUTTON_1 was held at power-on (set in setup())

float thresholdC = THRESH_DEFAULT;
float tempOffsetC = 0.0f;       // calibration vs a reference thermometer (OFFSET command)
float tempC = NAN;
bool  haveTemp = false, sensorFault = false;
bool  alarmOn = false, muted = false, forceSend = false;
uint32_t muteStart = 0;
uint32_t alarmStartMs = 0;      // when the alarm last turned on (start of the buzzer burst)

uint32_t seqNo = 0, seqReserved = 0;
uint32_t qOffset = 0;           // bytes of the queue file already delivered
bool     queuePending = false;
uint32_t drainFails = 0, lastDrainTry = 0;
uint32_t okCount = 0, failCount = 0, rejectedCount = 0, droppedCount = 0;
int      lastHttp = 0;
uint32_t lastServerOkMs = 0;
bool     everServerOk = false;
uint32_t wifiDownSince = 0;

struct Reading { uint32_t seq; char ts[24]; float temp; float thr; bool alert; };
enum class Result { Sent, Dropped, Retry };

// ---------------- Helpers ----------------
bool timeValid() { return time(nullptr) > 1700000000; }

bool secureStringEqual(const String& a, const String& b) {
  if (a.length() != b.length()) return false;
  uint8_t diff = 0;
  for (size_t i = 0; i < a.length(); ++i) diff |= (uint8_t)a[i] ^ (uint8_t)b[i];
  return diff == 0;
}

bool validDeviceId(const String& id) {
  if (id.length() < 1 || id.length() > 32) return false;
  for (size_t i = 0; i < id.length(); ++i) {
    const char c = id[i];
    if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
          (c >= '0' && c <= '9') || c == '-' || c == '_')) return false;
  }
  return true;
}

String hmacB64(const String& key, const String& msg) {
  uint8_t mac[32];
  const mbedtls_md_info_t* info = mbedtls_md_info_from_type(MBEDTLS_MD_SHA256);
  mbedtls_md_hmac(info, (const uint8_t*)key.c_str(), key.length(),
                  (const uint8_t*)msg.c_str(), msg.length(), mac);
  unsigned char out[64];
  size_t olen = 0;
  mbedtls_base64_encode(out, sizeof out - 1, &olen, mac, sizeof mac);
  out[olen] = 0;
  return String((const char*)out);
}

// Must match canonical() in server/app.py exactly.
String canonicalString(const Reading& r, bool buffered) {
  char b[160];
  snprintf(b, sizeof b, "%s|%lu|%s|%.2f|%.1f|%d|%d|%s", cfg.dev.c_str(), (unsigned long)r.seq, r.ts,
           (double)r.temp, (double)r.thr, r.alert ? 1 : 0, buffered ? 1 : 0, FW_VERSION);
  return String(b);
}

String buildJson(const Reading& r, bool buffered) {
  String sig = hmacB64(cfg.key, canonicalString(r, buffered));
  char b[400];
  snprintf(b, sizeof b,
           "{\"device_id\":\"%s\",\"seq\":%lu,\"ts\":\"%s\",\"temp_c\":%.2f,\"threshold_c\":%.1f,"
           "\"alert\":%s,\"buffered\":%s,\"fw\":\"%s\",\"sig\":\"%s\"}",
           cfg.dev.c_str(), (unsigned long)r.seq, r.ts, (double)r.temp, (double)r.thr,
           r.alert ? "true" : "false", buffered ? "true" : "false", FW_VERSION, sig.c_str());
  return String(b);
}

uint32_t nextSeq() {
  if (seqNo + 1 > seqReserved) {            // reserve a block so a reboot never reuses a number
    seqReserved = seqNo + SEQ_BLOCK;
    prefs.begin(NVS_NS, false);
    prefs.putUInt("seq", seqReserved);
    prefs.end();
  }
  return ++seqNo;
}

// ---------------- Credentials (NVS) ----------------
bool validDeviceId(const String& id);
bool allowedServerUrl(const String& u);

bool loadConfig() {
  prefs.begin(NVS_NS, false);
  cfg.ssid = prefs.getString("ssid", "");
  cfg.pass = prefs.getString("pass", "");
  cfg.url  = prefs.getString("url", "");
  cfg.dev  = prefs.getString("dev", "");
  cfg.key  = prefs.getString("key", "");
  thresholdC  = prefs.getFloat("thr", THRESH_DEFAULT);
  tempOffsetC = prefs.getFloat("off", 0.0f);
  seqReserved = prefs.getUInt("seq", 0);
  qOffset     = prefs.getUInt("qoff", 0);
  prefs.end();
  seqNo = seqReserved;
  if (thresholdC < THRESH_MIN || thresholdC > THRESH_MAX) thresholdC = THRESH_DEFAULT;
  return cfg.ssid.length() && allowedServerUrl(cfg.url) && validDeviceId(cfg.dev) && cfg.key.length();
}

void saveConfig() {
  prefs.begin(NVS_NS, false);
  prefs.putString("ssid", cfg.ssid);
  prefs.putString("pass", cfg.pass);
  prefs.putString("url", cfg.url);
  prefs.putString("dev", cfg.dev);
  prefs.putString("key", cfg.key);
  prefs.end();
}

// FORGET wipes everything this kit learned about its user: credentials, calibration offset, threshold,
// and the offline queue (readings that were never sent). Only the sequence counter is kept, so
// the server never sees it go backwards.
void forgetCredentials() {
  prefs.begin(NVS_NS, false);
  prefs.remove("ssid"); prefs.remove("pass"); prefs.remove("url"); prefs.remove("dev"); prefs.remove("key");
  prefs.remove("off"); prefs.remove("qoff"); prefs.remove("thr");
  prefs.end();
  cfg = Config();
  tempOffsetC = 0.0f;
  thresholdC = THRESH_DEFAULT;
  if (LittleFS.exists(QUEUE_PATH)) LittleFS.remove(QUEUE_PATH);
  qOffset = 0;
  queuePending = false;
  Serial.println("Credentials, calibration offset and offline queue erased.");
}

void printConfig() {
  Serial.print("  Wi-Fi SSID    : "); Serial.println(cfg.ssid);
  Serial.print("  Wi-Fi password: "); Serial.println(iotMasked(cfg.pass));
  Serial.print("  Server URL    : "); Serial.println(cfg.url);
  Serial.print("  Device ID     : "); Serial.println(cfg.dev);
  Serial.print("  Device secret : "); Serial.println(iotMasked(cfg.key));
}

String cleanUrl(String u) {
  u.trim();
  // HTTPS is the default. Plain HTTP is permitted only to private/local hosts for
  // classroom LAN testing; never send device credentials to a public HTTP server.
  if (!u.startsWith("http://") && !u.startsWith("https://")) u = "https://" + u;
  while (u.endsWith("/")) u.remove(u.length() - 1);
  return u;
}

bool allowedServerUrl(const String& u) {
  if (u.startsWith("https://")) return u.length() > 8;
  if (!u.startsWith("http://")) return false;
  String host = u.substring(7);
  int slash = host.indexOf('/');
  if (slash >= 0) host = host.substring(0, slash);
  int colon = host.indexOf(':');
  if (colon >= 0) host = host.substring(0, colon);
  host.toLowerCase();
  if (host == "localhost") return true;
  if (host.startsWith("127.") || host.startsWith("10.") || host.startsWith("192.168.")) return true;
  if (host.startsWith("172.")) {
    int dot = host.indexOf('.', 4);
    if (dot > 4) {
      int second = host.substring(4, dot).toInt();
      if (second >= 16 && second <= 31) return true;
    }
  }
  return false;
}

// The Serial Monitor does not echo (monitor_echo = no), so show each answer here instead,
// masking secrets so they never appear on screen.
String ask(const char* prompt, bool secret = false) {
  Serial.print(prompt);
  Serial.print(" ");
  String v = iotReadLine(0);
  Serial.println(secret ? iotMasked(v) : v);
  return v;
}

void runProvisioning() {
  Serial.println("\n=== Provisioning === (values are stored in NVS flash, never in source code)");
  do { cfg.ssid = ask("Wi-Fi SSID (2.4 GHz):"); } while (cfg.ssid.length() == 0);
  cfg.pass = ask("Wi-Fi password (empty for open network):", true);
  do {
    cfg.url = cleanUrl(ask("Server URL (HTTPS preferred; private LAN HTTP allowed, e.g. http://192.168.1.50:5050):"));
    if (!allowedServerUrl(cfg.url)) Serial.println("Use HTTPS, or HTTP only to localhost/private LAN.");
  } while (!allowedServerUrl(cfg.url));
  cfg.dev = ask("Device ID [guard-01]:");
  if (cfg.dev.length() == 0) cfg.dev = "guard-01";
  while (!validDeviceId(cfg.dev)) {
    Serial.println("Device ID must be 1-32 letters, digits, '-' or '_'.");
    cfg.dev = ask("Device ID:");
  }
  do { cfg.key = ask("Device secret (from setup_device.py):", true); } while (cfg.key.length() < 16);
  saveConfig();
  Serial.println("Saved:");
  printConfig();
}

// ---------------- Delivery ----------------
int sendPost(HTTPClient& http, const String& json, String& body) {
  http.addHeader("Content-Type", "application/json");
  int code = http.POST(json);
  if (code > 0) body = http.getString();
  http.end();
  return code;
}

int postReading(const String& json, String& body) {
  const String url = cfg.url + "/ingest";
  HTTPClient http;
  http.setConnectTimeout(HTTP_TIMEOUT_MS);
  http.setTimeout(HTTP_TIMEOUT_MS);
  if (cfg.url.startsWith("https://")) {
    WiFiClientSecure tls;
#ifdef HAVE_SERVER_CA
    tls.setCACert(SERVER_CA_PEM);          // authenticate the server using the configured CA
#else
    Serial.println("HTTPS refused: add firmware/include/server_ca.h with SERVER_CA_PEM.");
    return -1;                              // never silently disable certificate verification
#endif
    http.begin(tls, url);
    return sendPost(http, json, body);
  }
  if (!allowedServerUrl(cfg.url)) {
    Serial.println("HTTP refused: plaintext is allowed only for localhost/private LAN testing.");
    return -1;
  }
  WiFiClient plain;
  http.begin(plain, url);
  return sendPost(http, json, body);
}

void evaluateAlarm();

void applyServerThreshold(const JsonDocument& doc, uint32_t seq) {
  if (!doc["threshold_c"].is<float>() || !doc["sig"].is<const char*>()) return;
  const float thr = doc["threshold_c"].as<float>();
  char m[80];
  snprintf(m, sizeof m, "%s|%lu|%.1f", cfg.dev.c_str(), (unsigned long)seq, (double)thr);
  if (!secureStringEqual(hmacB64(cfg.key, String(m)), String(doc["sig"].as<const char*>()))) {
    Serial.println("Server reply signature INVALID: ignoring threshold.");
    return;
  }
  if (thr < THRESH_MIN || thr > THRESH_MAX || fabsf(thr - thresholdC) < 0.05f) return;
  thresholdC = thr;
  prefs.begin(NVS_NS, false);
  prefs.putFloat("thr", thr);
  prefs.end();
  Serial.printf("Threshold updated from server: %.1f C\n", thr);
  // Re-decide NORMAL/WARNING/DANGER now so LEDs, buzzer and OLED follow the new limit at once.
  // Raising the limit above the current temperature ends the alarm immediately (the 2 C hysteresis only
  // applies to normal temperature wobble, not to a deliberate limit change).
  if (alarmOn && haveTemp && tempC < thresholdC) {
    alarmOn = false; muted = false; forceSend = true;
    Serial.printf("Alarm cleared by new limit: %.2f C < %.1f C\n", tempC, thresholdC);
  } else {
    evaluateAlarm();
  }
}

// Send one already-signed JSON line. Retry = try again later; Sent/Dropped = move on.
Result deliver(const String& json, uint32_t seq) {
  if (WiFi.status() != WL_CONNECTED) return Result::Retry;
  String body;
  const int code = postReading(json, body);
  lastHttp = code;
  if (code == 200) {
    okCount++; everServerOk = true; lastServerOkMs = millis();
    JsonDocument doc;
    if (!deserializeJson(doc, body)) applyServerThreshold(doc, seq);
    return Result::Sent;
  }
  if (code == 409) { everServerOk = true; lastServerOkMs = millis(); return Result::Dropped; }   // already stored
  if (code == 400 || code == 401 || code == 403) {   // will never succeed: do not block the queue
    rejectedCount++;
    Serial.printf("Server rejected seq %lu with HTTP %d (check device secret / clock)\n", (unsigned long)seq, code);
    return Result::Dropped;
  }
  failCount++;                                       // timeout, 429, 5xx, no route: keep and retry
  return Result::Retry;
}

// ---------------- Offline queue (LittleFS) ----------------
bool enqueue(const Reading& r) {
  File f = LittleFS.open(QUEUE_PATH, FILE_APPEND);
  if (!f) { droppedCount++; return false; }
  if (f.size() > QUEUE_MAX_BYTES) { f.close(); droppedCount++; return false; }   // full: counted, not silent
  f.print(buildJson(r, true));   // stored as "buffered": the signature covers that flag
  f.print('\n');
  f.close();
  queuePending = true;
  return true;
}

void saveQueueOffset(uint32_t v) {
  prefs.begin(NVS_NS, false);
  prefs.putUInt("qoff", v);
  prefs.end();
}

void drainTick() {
  if (!queuePending || WiFi.status() != WL_CONNECTED) return;
  uint32_t gap = 200;                       // fast while the server answers; backs off 1 s, 2 s ... 30 s on failure
  if (drainFails > 0) {
    gap = 1000UL << (drainFails > 5 ? 5 : drainFails);
    if (gap > 30000UL) gap = 30000UL;
  }
  if (millis() - lastDrainTry < gap) return;
  lastDrainTry = millis();

  File f = LittleFS.open(QUEUE_PATH, FILE_READ);
  if (!f) { queuePending = false; qOffset = 0; return; }
  if (qOffset >= f.size()) {               // fully delivered
    f.close();
    LittleFS.remove(QUEUE_PATH);
    qOffset = 0; queuePending = false; saveQueueOffset(0);
    Serial.println("Queue drained.");
    return;
  }
  f.seek(qOffset);
  String line = f.readStringUntil('\n');
  f.close();
  const uint32_t consumed = line.length() + 1;
  JsonDocument doc;
  if (line.length() < 20 || deserializeJson(doc, line)) { qOffset += consumed; return; }   // skip a corrupt line
  const Result res = deliver(line, doc["seq"].as<uint32_t>());
  if (res == Result::Retry) { drainFails++; return; }
  drainFails = 0;
  qOffset += consumed;
  static uint8_t sinceSave = 0;
  if (++sinceSave >= 16) { sinceSave = 0; saveQueueOffset(qOffset); }   // persist progress so a reboot resumes
}

// ---------------- Sensing + alarm ----------------
enum class Level { Normal, Warning, Danger };
// DANGER = alarm latched (>= limit, stays until limit - 2 C). WARNING = within 2 C of the limit (matches the dashboard).
Level currentLevel() {
  if (alarmOn) return Level::Danger;
  if (haveTemp && tempC >= thresholdC - HYST_C) return Level::Warning;
  return Level::Normal;
}

void sampleTick() {
  static uint32_t last = 0;
  static bool sampled = false;
  if (sampled && millis() - last < SAMPLE_MS) return;
  sampled = true; last = millis();

  if (!bmpOk) bmpOk = bmp.begin(IoTPins::BMP280_ADDR);   // try again if it was missing or dropped
  float t = bmpOk ? bmp.readTemperature() : NAN;
  if (isnan(t) || t < -40.0f || t > 85.0f) {
    sensorFault = true; bmpOk = false;                    // next sample re-initialises the sensor
    Serial.println("Sensor fault: no valid BMP280 reading.");
    return;
  }
  sensorFault = false;
  tempC = t + tempOffsetC;
  haveTemp = true;
  evaluateAlarm();
}

void evaluateAlarm() {
  if (!haveTemp) return;
  if (!alarmOn && tempC >= thresholdC) {
    alarmOn = true; muted = false;
    alarmStartMs = millis();      // starts the BUZZ_BURST_MS beep
    forceSend = true;             // tell the server right away, so the phone push goes out within seconds
    Serial.printf("ALARM ON: %.2f C >= %.1f C\n", tempC, thresholdC);
  } else if (alarmOn && tempC < thresholdC - HYST_C) {
    alarmOn = false; muted = false;
    forceSend = true;
    Serial.printf("Alarm cleared: %.2f C\n", tempC);
  }
}

void alarmTick() {
  static bool buzzing = false;
  if (muted && millis() - muteStart >= MUTE_MS) muted = false;
  const bool inBurst = alarmOn && millis() - alarmStartMs < BUZZ_BURST_MS;   // only the first few seconds
  const bool want = inBurst && !muted && ((millis() / 400) % 2 == 0);       // 400 ms on / 400 ms off
  if (want != buzzing) {
    buzzing = want;
    ledcWriteTone(BUZZER_CH, want ? BUZZER_HZ : 0);
  }
  const Level lv = currentLevel();
  digitalWrite(IoTPins::LED_1, (lv == Level::Danger || sensorFault) ? HIGH : LOW);    // red: danger (or sensor error)
  digitalWrite(IoTPins::LED_2, (lv == Level::Warning && !sensorFault) ? HIGH : LOW);  // yellow: warning
  digitalWrite(IoTPins::LED_3, (lv == Level::Normal && !sensorFault) ? HIGH : LOW);   // green: normal
}

// The press is latched by an interrupt, so it is never missed while loop() is busy (HTTP POSTs, queue replay).
volatile bool buttonPressed = false;
volatile uint32_t buttonIsrMs = 0;
void IRAM_ATTR onButton() {
  const uint32_t t = millis();
  if (t - buttonIsrMs > 150) { buttonIsrMs = t; buttonPressed = true; }   // 150 ms debounce
}

void buttonTick() {
  if (!buttonPressed) return;
  buttonPressed = false;
  if (!alarmOn) { Serial.println("Button pressed (alarm is not active)."); return; }
  if (millis() - alarmStartMs >= BUZZ_BURST_MS) { Serial.println("Button pressed (buzzer already finished)."); return; }
  muted = !muted;                                  // press once to silence the buzzer, again to bring it back
  if (muted) muteStart = millis();
  Serial.println(muted ? "Buzzer muted for up to 10 min." : "Buzzer unmuted.");
}

// ---------------- Sending ----------------
void sendTick() {
  static uint32_t last = 0;
  static bool sent = false;
  if (sent && !forceSend && millis() - last < SEND_MS) return;
  if (!haveTemp || !timeValid()) return;          // need a real reading and a real clock
  sent = true; last = millis(); forceSend = false;

  Reading r;
  r.seq = nextSeq();
  time_t now = time(nullptr);
  struct tm tmv;
  gmtime_r(&now, &tmv);
  strftime(r.ts, sizeof r.ts, "%Y-%m-%dT%H:%M:%SZ", &tmv);
  r.temp = tempC;
  r.thr = thresholdC;
  r.alert = alarmOn;

  if (!queuePending && WiFi.status() == WL_CONNECTED) {
    if (deliver(buildJson(r, false), r.seq) != Result::Retry) return;
  }
  static uint32_t lastQueued = 0;
  if (lastQueued && millis() - lastQueued < QUEUE_EVERY_MS) return;   // offline: thin out to one per 10 s
  lastQueued = millis();
  enqueue(r);   // anything older is still waiting, or the send failed: keep order via the queue
}

// ---------------- Wi-Fi / time ----------------
void maintainWiFi() {
  static uint32_t lastBegin = 0;
  static bool started = false, wasUp = false;
  if (cfg.ssid.length() == 0) return;
  const bool up = WiFi.status() == WL_CONNECTED;
  if (up && !wasUp) { Serial.print("Wi-Fi: connected, IP "); Serial.println(WiFi.localIP()); }
  if (!up && wasUp) Serial.println("Wi-Fi: connection lost");
  wasUp = up;
  if (up) wifiDownSince = 0;
  else if (wifiDownSince == 0) wifiDownSince = millis();
  if (!up && (!started || millis() - lastBegin >= WIFI_RETRY_MS)) {
    started = true; lastBegin = millis();
    Serial.print("Wi-Fi: connecting to "); Serial.println(cfg.ssid);
    WiFi.disconnect();
    WiFi.begin(cfg.ssid.c_str(), cfg.pass.c_str());
  }
  if (!up && wifiDownSince && millis() - wifiDownSince > WIFI_REBOOT_MS) {
    Serial.println("Wi-Fi down for 6 h: rebooting to recover.");
    delay(100);
    ESP.restart();
  }
}

void maintainTime() {
  static bool started = false;
  if (!started && WiFi.status() == WL_CONNECTED) {
    configTime(0, 0, "pool.ntp.org", "time.nist.gov");   // SNTP keeps the clock disciplined afterwards
    started = true;
  }
}

// ---------------- Display ----------------
void drawDisplay() {
  static uint32_t last = 0;
  if (!displayOk || millis() - last < 500) return;
  last = millis();
  auto& d = iotDisplay();
  const bool wifiUp = WiFi.status() == WL_CONNECTED;
  const bool srvOk = everServerOk && millis() - lastServerOkMs < SERVER_OK_WINDOW_MS;
  d.clearDisplay();

  const bool flash = (millis() / 500) % 2 == 0;
  const bool invert = (alarmOn && flash) || sensorFault;
  d.fillRect(0, 0, 128, 11, invert ? SSD1306_WHITE : SSD1306_BLACK);
  d.setTextSize(1);
  d.setTextColor(invert ? SSD1306_BLACK : SSD1306_WHITE);
  d.setCursor(2, 2);
  if (sensorFault)    d.print("SENSOR ERROR");
  else if (alarmOn)   d.print(muted ? "DANGER (muted)" : "DANGER!");
  else if (currentLevel() == Level::Warning) d.print("WARNING");
  else                d.print("Normal");
  d.setCursor(100, 2); d.print(TEAM_ID);

  d.setTextColor(SSD1306_WHITE);
  d.setTextSize(3);
  d.setCursor(0, 17);
  if (haveTemp) { d.print(tempC, 1); d.print("C"); } else d.print("--");

  d.setTextSize(1);
  d.setCursor(0, 44);
  d.print("Limit "); d.print(thresholdC, 1); d.print("C  seq "); d.print(seqNo);
  d.setCursor(0, 55);
  d.print("Wi-Fi "); d.print(wifiUp ? "ok" : "--");
  d.print("  Srv "); d.print(srvOk ? "ok" : "--");
  if (queuePending) d.print("  Buf");
  d.display();
}

// ---------------- Serial console ----------------
void printStatus() {
  Serial.printf("Team %s  device %s  fw %s  uptime %lus\n", TEAM_ID, cfg.dev.c_str(), FW_VERSION, millis() / 1000);
  printConfig();
  Serial.printf("  temp %.2f C (offset %+.2f)  limit %.1f C  alarm %s  sensor %s\n", tempC, tempOffsetC, thresholdC,
                alarmOn ? "ON" : "off", sensorFault ? "FAULT" : "ok");
  Serial.printf("  Wi-Fi %s  time %s  last HTTP %d\n", WiFi.status() == WL_CONNECTED ? "up" : "down",
                timeValid() ? "synced" : "NOT synced", lastHttp);
  Serial.printf("  sent ok %lu  failed %lu  rejected %lu  dropped(queue full) %lu  seq %lu  queue %s\n",
                (unsigned long)okCount, (unsigned long)failCount, (unsigned long)rejectedCount,
                (unsigned long)droppedCount, (unsigned long)seqNo, queuePending ? "pending" : "empty");
}

void handleCommand(String line) {
  line.trim();
  if (line.length() == 0) return;
  Serial.print("> "); Serial.println(line);   // echo (the monitor does not); commands carry no secrets
  String up = line; up.toUpperCase();
  if (up == "HELP") { Serial.println("Commands: HELP | STATUS | OFFSET <c> | PROVISION | FORGET"); return; }
  if (up == "STATUS") { printStatus(); return; }
  if (up.startsWith("OFFSET ")) {
    if (!privilegedConsoleUnlocked) {
      Serial.println("LOCKED: hold BUTTON_1 while powering on to enable calibration/provisioning commands.");
      return;
    }
    String value = line.substring(7);
    value.trim();
    if (value.length() == 0) { Serial.println("Usage: OFFSET <c>"); return; }
    char* end = nullptr;
    const float parsed = strtof(value.c_str(), &end);
    if (end == value.c_str() || *end != '\0' || !isfinite(parsed) || parsed < -10.0f || parsed > 10.0f) {
      Serial.println("OFFSET must be a number from -10 to 10 C.");
      return;
    }
    tempOffsetC = parsed;
    prefs.begin(NVS_NS, false); prefs.putFloat("off", tempOffsetC); prefs.end();
    Serial.printf("Calibration offset set to %+.2f C\n", tempOffsetC);
    return;
  }
  if (up == "FORGET") {
    if (!privilegedConsoleUnlocked) {
      Serial.println("LOCKED: hold BUTTON_1 while powering on to enable privileged commands.");
      return;
    }
    forgetCredentials(); Serial.println("Rebooting..."); delay(200); ESP.restart(); return;
  }
  if (up == "PROVISION") {
    if (!privilegedConsoleUnlocked) {
      Serial.println("LOCKED: hold BUTTON_1 while powering on to enable privileged commands.");
      return;
    }
    esp_task_wdt_delete(NULL);   // typing can take longer than the watchdog timeout
    runProvisioning();
    Serial.println("Rebooting..."); delay(200); ESP.restart();
    return;
  }
  Serial.println("ERR unknown command. Type HELP");
}

void pollConsole() {
  static String buf;
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') { handleCommand(buf); buf = ""; continue; }
    if (buf.length() < 80) buf += c;
  }
}

// ---------------- Arduino entry points ----------------
void setup() {
  pinMode(IoTPins::LED_1, OUTPUT);
  pinMode(IoTPins::LED_2, OUTPUT);
  pinMode(IoTPins::LED_3, OUTPUT);
  pinMode(IoTPins::BUTTON_1, INPUT_PULLUP);
  privilegedConsoleUnlocked = (digitalRead(IoTPins::BUTTON_1) == LOW);
  attachInterrupt(digitalPinToInterrupt(IoTPins::BUTTON_1), onButton, FALLING);   // LOW = pressed

  // Power-on self test: red, yellow, green, then a short beep, so wiring can be checked by eye and ear.
  ledcSetup(BUZZER_CH, BUZZER_HZ, 8);          // passive buzzer via LEDC tone (works on arduino-esp32 2.x)
  ledcAttachPin(IoTPins::BUZZER, BUZZER_CH);
  ledcWriteTone(BUZZER_CH, 0);
  const uint8_t selfTest[3] = {IoTPins::LED_1, IoTPins::LED_2, IoTPins::LED_3};   // red, yellow, green
  for (uint8_t pin : selfTest) { digitalWrite(pin, HIGH); delay(250); digitalWrite(pin, LOW); }
  ledcWriteTone(BUZZER_CH, BUZZER_HZ); delay(200); ledcWriteTone(BUZZER_CH, 0);

  iotStartSerial("Overheat Guard");
  Serial.println(privilegedConsoleUnlocked
    ? "Privileged console unlocked for this boot (button held)."
    : "Privileged console locked (hold BUTTON_1 during power-on to unlock).");
  iotInitI2C();
  iotInitSPI();
  displayOk = iotInitDisplay();

  bmpOk = bmp.begin(IoTPins::BMP280_ADDR);
  Serial.println(bmpOk ? "BMP280 OK at 0x76" : "BMP280 not found (will keep retrying)");

  if (!LittleFS.begin(true)) Serial.println("LittleFS mount failed: offline buffer unavailable.");

  Serial.println("Type PROVISION (new credentials) or FORGET (erase) within 3 s...");
  if (displayOk) iotDisplayLines("Overheat Guard " TEAM_ID, "PROVISION/FORGET?", "(3 s, Serial)");
  String cmd = iotReadLine(3000);
  cmd.toUpperCase();
  if (cmd.length()) { Serial.print("> "); Serial.println(cmd); }
  if (cmd == "FORGET" && privilegedConsoleUnlocked) forgetCredentials();
  else if (cmd == "FORGET") Serial.println("FORGET ignored: hold BUTTON_1 during power-on.");

  bool haveCfg = loadConfig();
  if (cmd == "PROVISION" && privilegedConsoleUnlocked) {
    if (displayOk) iotDisplayLines("Provisioning:", "use Serial Monitor");
    runProvisioning();
    haveCfg = loadConfig();
  } else if (cmd == "PROVISION") {
    Serial.println("PROVISION ignored: hold BUTTON_1 during power-on.");
  }
  if (haveCfg) {
    Serial.println("Credentials loaded from NVS:");
    printConfig();
  } else {
    Serial.println("No credentials: running LOCAL-ONLY (alarm works, nothing is sent). "
                   "Hold BUTTON_1 at power-on and type PROVISION to set up.");
  }
  if (LittleFS.exists(QUEUE_PATH)) {
    File f = LittleFS.open(QUEUE_PATH, FILE_READ);
    if (f && qOffset >= f.size()) qOffset = 0;
    queuePending = f && f.size() > 0;
    if (f) f.close();
  }

  WiFi.persistent(false);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  esp_task_wdt_init(30, true);   // reboot if loop() ever hangs for 30 s
  esp_task_wdt_add(NULL);
}

void loop() {
  esp_task_wdt_reset();
  pollConsole();
  maintainWiFi();
  maintainTime();
  sampleTick();
  alarmTick();
  buttonTick();
  if (haveTemp && cfg.key.length()) {
    sendTick();
    drainTick();
  }
  drawDisplay();
  delay(10);
}
