// P13 — see device_config.h.
#include "device_config.h"

#include <Arduino.h>
#include <Preferences.h>
#include <WiFi.h>
#include <esp_mac.h>
#include <config_cmd.h>
#include <string.h>

#include "cloud.h"
#include "config.h"
#include "wifi_setup.h"

// Developer builds may carry defaults in secrets.h; the generic build (-DZC_GENERIC) never does.
#if __has_include("secrets.h") && !defined(ZC_GENERIC)
#include "secrets.h"
#endif
#ifndef SUPABASE_URL
#define SUPABASE_URL ""
#endif
#ifndef ESP32_DEVICE_KEY
#define ESP32_DEVICE_KEY ""
#endif
#ifndef SETUP_AP_PASSWORD
#define SETUP_AP_PASSWORD ""
#endif

static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static DeviceConfig s_cfg;
static volatile uint32_t s_version = 0;

static bool placeholder(const char* s) {
  return s[0] == 0 || strstr(s, "<project-ref>") != nullptr || strstr(s, "paste-the") != nullptr ||
         strstr(s, "change-me") != nullptr;
}

static void put(char* dst, size_t cap, const char* src) {
  strncpy(dst, src, cap - 1);
  dst[cap - 1] = 0;
}

void deviceConfigBegin() {
  DeviceConfig c = {};
  Preferences p;
  String url, key, ap;
  if (p.begin("cfg", true)) {
    url = p.getString("url", "");
    key = p.getString("key", "");
    ap = p.getString("ap", "");
    p.end();
  }
  put(c.url, sizeof(c.url), url.length() ? url.c_str() : (placeholder(SUPABASE_URL) ? "" : SUPABASE_URL));
  put(c.key, sizeof(c.key), key.length() ? key.c_str() : (placeholder(ESP32_DEVICE_KEY) ? "" : ESP32_DEVICE_KEY));
  if (ap.length() >= 8) {
    put(c.ap_pass, sizeof(c.ap_pass), ap.c_str());
  } else if (!placeholder(SETUP_AP_PASSWORD) && strlen(SETUP_AP_PASSWORD) >= 8) {
    put(c.ap_pass, sizeof(c.ap_pass), SETUP_AP_PASSWORD);
  } else {
    // Per-board default: "zc-" + last 6 hex digits of the MAC (shown in the Windows app).
    uint8_t mac[6];
    esp_efuse_mac_get_default(mac);
    snprintf(c.ap_pass, sizeof(c.ap_pass), "zc-%02x%02x%02x", mac[3], mac[4], mac[5]);
  }
  portENTER_CRITICAL(&s_mux);
  s_cfg = c;
  s_version = s_version + 1;
  portEXIT_CRITICAL(&s_mux);
  Serial.printf("[cfg] server %s, key %s\n", c.url[0] ? c.url : "(not set)", c.key[0] ? "set" : "(not set)");
}

DeviceConfig deviceConfigGet() {
  portENTER_CRITICAL(&s_mux);
  DeviceConfig c = s_cfg;
  portEXIT_CRITICAL(&s_mux);
  return c;
}

bool deviceConfigReady() {
  DeviceConfig c = deviceConfigGet();
  return c.url[0] && c.key[0];
}

uint32_t deviceConfigVersion() { return s_version; }

static bool save(const protocol::ConfigCommand& cmd) {
  Preferences p;
  if (!p.begin("cfg", false)) return false;
  if (cmd.has_url) p.putString("url", cmd.url);
  if (cmd.has_key) p.putString("key", cmd.key);
  if (cmd.has_ap) p.putString("ap", cmd.ap_pass);
  p.end();
  portENTER_CRITICAL(&s_mux);
  if (cmd.has_url) put(s_cfg.url, sizeof(s_cfg.url), cmd.url);
  if (cmd.has_key) put(s_cfg.key, sizeof(s_cfg.key), cmd.key);
  if (cmd.has_ap) put(s_cfg.ap_pass, sizeof(s_cfg.ap_pass), cmd.ap_pass);
  s_version = s_version + 1;
  portEXIT_CRITICAL(&s_mux);
  if (cmd.has_wifi && !wifiCredsSave(cmd.ssid, cmd.pass)) return false;
  return true;
}

static void answerInfo() {
  DeviceConfig c = deviceConfigGet();
  WifiCreds w;
  bool have = wifiCredsGet(&w);
  String mac = WiFi.macAddress();
  String ip = WiFi.status() == WL_CONNECTED ? WiFi.localIP().toString() : String("");
  protocol::DeviceInfo d = {FIRMWARE_VERSION, mac.c_str(), have ? w.ssid : "", WiFi.status() == WL_CONNECTED,
                            ip.c_str(), WiFi.status() == WL_CONNECTED ? (int)WiFi.RSSI() : 0, c.url, c.key[0] != 0,
                            cloudLastHttpCode(), c.ap_pass};
  static char out[640];
  if (protocol::buildInfo(d, out, sizeof(out))) Serial.println(out);
}

static void answer(bool ok, const char* error) {
  static char out[160];
  if (protocol::buildResult(ok, error, out, sizeof(out))) Serial.println(out);
}

void serialConfigPoll() {
  static char line[512];
  static size_t len = 0;
  while (Serial.available()) {
    int ch = Serial.read();
    if (ch < 0) break;
    if (ch == '\r') continue;
    if (ch != '\n') {
      if (len < sizeof(line) - 1) line[len++] = (char)ch;
      else len = sizeof(line);  // too long: drop until the newline
      continue;
    }
    if (len >= sizeof(line)) {
      len = 0;
      answer(false, "line too long");
      continue;
    }
    line[len] = 0;
    len = 0;
    if (line[0] != '{') continue;  // not for us
    protocol::ConfigCommand cmd;
    if (!protocol::parseConfigCommand(line, &cmd)) {
      answer(false, cmd.error);
      continue;
    }
    switch (cmd.kind) {
      case protocol::ConfigCommand::INFO:
        answerInfo();
        break;
      case protocol::ConfigCommand::SET:
        if (save(cmd)) {
          Serial.printf("[cfg] saved%s%s%s%s\n", cmd.has_url ? " url" : "", cmd.has_key ? " key" : "",
                        cmd.has_wifi ? " wifi" : "", cmd.has_ap ? " setup-password" : "");
          answer(true, "");
        } else {
          answer(false, "could not save to flash");
        }
        break;
      case protocol::ConfigCommand::REBOOT:
        answer(true, "");
        Serial.flush();
        delay(200);  // config task, not the relay loop
        ESP.restart();
        break;
      default:
        break;
    }
  }
}
