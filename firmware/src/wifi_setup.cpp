// P4.7 — Wi-Fi setup page. See wifi_setup.h.
#include "wifi_setup.h"

#include <Arduino.h>
#include <DNSServer.h>
#include <Preferences.h>
#include <WebServer.h>
#include <WiFi.h>
#include <core.h>
#include <string.h>

#include "cloud.h"
#include "config.h"
#include "state.h"

#include "device_config.h"

// Developer builds may have a fallback network in secrets.h; the generic build never does.
#if __has_include("secrets.h") && !defined(ZC_GENERIC)
#include "secrets.h"
#endif
#ifndef WIFI_SSID
#define WIFI_SSID ""
#define WIFI_PASSWORD ""
#endif


static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;
static WifiCreds s_creds;
static bool s_have = false;
static volatile uint32_t s_version = 0;
static volatile bool s_active = false;

static WebServer s_server(80);
static DNSServer s_dns;
static uint32_t s_lastRequest = 0;
static bool s_everConnected = false;

// ---------- credentials (NVS) ----------

static void setCreds(const char* ssid, const char* pass, bool have) {
  portENTER_CRITICAL(&s_mux);
  memset(&s_creds, 0, sizeof(s_creds));
  if (have) {
    strncpy(s_creds.ssid, ssid, sizeof(s_creds.ssid) - 1);
    strncpy(s_creds.pass, pass, sizeof(s_creds.pass) - 1);
  }
  s_have = have;
  s_version = s_version + 1;
  portEXIT_CRITICAL(&s_mux);
}

static bool fallbackValid() {
  return !core::wifiSsidIsPlaceholder(WIFI_SSID) && core::wifiSsidValid(WIFI_SSID) &&
         core::wifiPasswordValid(WIFI_PASSWORD);
}

bool wifiFallbackGet(WifiCreds* out) {
  if (!fallbackValid()) return false;
  WifiCreds primary;
  if (wifiCredsGet(&primary) && strcmp(primary.ssid, WIFI_SSID) == 0 &&
      strcmp(primary.pass, WIFI_PASSWORD) == 0) {
    return false;  // same as the saved one
  }
  memset(out, 0, sizeof(*out));
  strncpy(out->ssid, WIFI_SSID, sizeof(out->ssid) - 1);
  strncpy(out->pass, WIFI_PASSWORD, sizeof(out->pass) - 1);
  return true;
}

static void loadCreds() {
  Preferences p;
  String ssid, pass;
  if (p.begin("wifi", true)) {
    ssid = p.getString("ssid", "");
    pass = p.getString("pass", "");
    p.end();
  }
  if (core::wifiSsidValid(ssid.c_str())) {
    setCreds(ssid.c_str(), pass.c_str(), true);
    Serial.printf("[wifi] saved network: %s\n", ssid.c_str());
  } else if (fallbackValid()) {
    setCreds(WIFI_SSID, WIFI_PASSWORD, true);  // only the built-in network
    Serial.printf("[wifi] using built-in network: %s\n", WIFI_SSID);
  } else {
    setCreds("", "", false);
    Serial.println("[wifi] no Wi-Fi saved yet");
  }
}

static bool saveCreds(const char* ssid, const char* pass) {
  Preferences p;
  if (!p.begin("wifi", false)) return false;
  bool ok = p.putString("ssid", ssid) > 0;
  p.putString("pass", pass);
  p.end();
  if (ok) setCreds(ssid, pass, true);
  return ok;
}

static void forgetCreds() {
  Preferences p;
  if (p.begin("wifi", false)) {
    p.clear();
    p.end();
  }
  setCreds("", "", false);
}

bool wifiCredsGet(WifiCreds* out) {
  portENTER_CRITICAL(&s_mux);
  bool have = s_have;
  if (have) *out = s_creds;
  portEXIT_CRITICAL(&s_mux);
  return have;
}

uint32_t wifiCredsVersion() { return s_version; }

bool wifiCredsSave(const char* ssid, const char* pass) {
  if (!core::wifiSsidValid(ssid) || !core::wifiPasswordValid(pass)) return false;
  return saveCreds(ssid, pass);
}
bool wifiSetupActive() { return s_active; }

// ---------- page ----------

static String esc(const char* s) {
  static char buf[200];
  core::htmlEscape(s, buf, sizeof(buf));
  return String(buf);
}

static const char kHead[] PROGMEM =
    "<!doctype html><html><head><meta charset=utf-8>"
    "<meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>Zone Control setup</title><style>"
    "body{font-family:system-ui,sans-serif;max-width:560px;margin:0 auto;padding:16px;background:#f6f6fa;color:#222}"
    "h1{font-size:1.3em}h2{font-size:1.05em;margin-top:1.4em}"
    ".card{background:#fff;border-radius:12px;padding:14px;margin:10px 0;box-shadow:0 1px 3px #0002}"
    "td{padding:4px 8px 4px 0;vertical-align:top}.ok{color:#1a7f37;font-weight:600}.bad{color:#b42318;font-weight:600}"
    "input,select,button{font-size:1em;padding:9px;margin:4px 0;width:100%;box-sizing:border-box}"
    "button{background:#4a5d8f;color:#fff;border:0;border-radius:20px}.sec{background:#888}"
    ".relays span{display:inline-block;width:22%;margin:2px;padding:6px 0;text-align:center;border-radius:6px;background:#ddd}"
    ".relays .on{background:#2e7d32;color:#fff}small{color:#666}"
    "</style></head><body><h1>Zone Control &middot; ESP32 setup</h1>";

static String statusCard() {
  String h = "<div class=card><table>";
  h += "<tr><td>Firmware</td><td>" FIRMWARE_VERSION "</td></tr>";

  WifiCreds c;
  bool have = wifiCredsGet(&c);
  h += "<tr><td>Saved Wi-Fi</td><td>" + (have ? esc(c.ssid) : String("<span class=bad>none</span>")) + "</td></tr>";
  if (WiFi.status() == WL_CONNECTED) {
    h += "<tr><td>Wi-Fi</td><td><span class=ok>connected</span> &middot; " + WiFi.localIP().toString() +
         " &middot; " + String(WiFi.RSSI()) + " dBm</td></tr>";
  } else {
    h += "<tr><td>Wi-Fi</td><td><span class=bad>not connected</span>";
    String trying = cloudWifiTrying();
    if (trying.length()) h += " &middot; trying " + esc(trying.c_str());
    const char* why = core::wifiReasonText(cloudWifiLastReason());
    if (why[0]) h += "<br><b>" + String(why) + "</b>";
    h += "</td></tr>";
  }
  WifiCreds fb;
  if (wifiFallbackGet(&fb)) h += "<tr><td>Built-in fallback</td><td>" + esc(fb.ssid) + "</td></tr>";

  bool everOk;
  uint32_t lastOk;
  bool actual[8], manual[8];
  portENTER_CRITICAL(&g_mux);
  everOk = g_state.ever_ok;
  lastOk = g_state.last_ok_ms;
  for (int i = 0; i < 8; i++) {
    actual[i] = g_state.actual[i];
    manual[i] = g_state.manual[i];
  }
  portEXIT_CRITICAL(&g_mux);

  int code = cloudLastHttpCode();
  h += "<tr><td>Supabase</td><td>";
  if (everOk && core::elapsed(millis(), lastOk) < OFFLINE_AFTER_MS) {
    h += "<span class=ok>syncing</span> &middot; last OK " + String(core::elapsed(millis(), lastOk) / 1000) + " s ago";
  } else if (code == 401) {
    h += "<span class=bad>device key rejected (401)</span> &middot; set the ESP32 key in the Zone Control app (tab ESP32)";
  } else if (code == 0) {
    h += "<span class=bad>not synced yet</span>";
  } else {
    h += "<span class=bad>failing</span> &middot; last result " + String(code);
  }
  h += "</td></tr></table>";

  h += "<h2>Relays (actual)</h2><div class=relays>";
  static const char* names[8] = {"Fan 1", "Fan 2", "Fan 3", "Fan 4", "Light 1", "Light 2", "Light 3", "Light 4"};
  for (int i = 0; i < 8; i++) {
    h += String("<span class='") + (actual[i] ? "on" : "") + "'>" + names[i] + (manual[i] ? " &#9995;" : "") + "</span>";
  }
  h += "</div><small>&#9995; = wall switch ON. Control relays from the Android app.</small></div>";
  return h;
}

static String wifiForm() {
  String h = "<div class=card><h2 style='margin-top:0'>Wi-Fi network</h2><form method=post action=/save>";
  h += "<small>The ESP32 works only with <b>2.4 GHz</b> Wi-Fi. Phone hotspot: turn on "
       "<i>Extend compatibility</i> / <i>Maximize compatibility</i> or pick the 2.4 GHz band. "
       "The list below shows the networks the ESP32 can see.</small><br>";
  h += "<label>Network name (SSID)</label><input name=ssid list=nets maxlength=32 required autocomplete=off>";
  h += "<datalist id=nets>";
  int n = WiFi.scanComplete();
  if (n > 0) {
    for (int i = 0; i < n && i < 20; i++) {
      String s = WiFi.SSID(i);
      if (s.length()) h += "<option value='" + esc(s.c_str()) + "'>" + String(WiFi.RSSI(i)) + " dBm</option>";
    }
  }
  h += "</datalist>";
  if (n == WIFI_SCAN_RUNNING) h += "<small>Scanning for networks&hellip; reload in a few seconds.</small>";
  else if (n > 0) h += "<small>" + String(n) + " networks found &mdash; tap the box to pick one.</small>";
  h += "<label>Password</label><input name=pass id=pw type=password maxlength=63 autocomplete=off>";
  h += "<label style='font-size:.9em'><input type=checkbox style='width:auto' "
       "onclick=\"pw.type=this.checked?'text':'password'\"> show password</label>";
  h += "<button>Save and connect</button></form>";
  h += "<form method=post action=/scan><button class=sec>Scan again</button></form>";
  h += "<form method=post action=/forget onsubmit=\"return confirm('Forget the saved Wi-Fi?')\">"
       "<button class=sec>Forget saved Wi-Fi</button></form></div>";
  return h;
}

static void sendPage(const String& message) {
  s_lastRequest = millis();
  String h = FPSTR(kHead);
  if (message.length()) h += "<div class=card>" + message + "</div>";
  h += statusCard();
  h += wifiForm();
  h += "<small>This page closes by itself a few minutes after the ESP32 is online. "
       "Hold the BOOT button for 3 s to open it again.</small></body></html>";
  s_server.sendHeader("Cache-Control", "no-store");
  s_server.send(200, "text/html; charset=utf-8", h);
}

static void handleRoot() { sendPage(""); }

static void handleSave() {
  String ssid = s_server.arg("ssid");
  String pass = s_server.arg("pass");
  ssid.trim();
  if (!core::wifiSsidValid(ssid.c_str())) {
    sendPage("<span class=bad>Network name must be 1&ndash;32 characters.</span>");
    return;
  }
  if (!core::wifiPasswordValid(pass.c_str())) {
    sendPage("<span class=bad>Password must be empty (open network) or 8&ndash;63 characters.</span>");
    return;
  }
  String note;
  int n = WiFi.scanComplete();
  bool exact = false;
  for (int i = 0; i < n; i++) {
    if (WiFi.SSID(i) == ssid) exact = true;
  }
  for (int i = 0; i < n && !exact; i++) {
    String real = WiFi.SSID(i);
    if (core::ssidLooseEqual(ssid.c_str(), real.c_str())) {
      note = "Using the exact name <b>" + esc(real.c_str()) + "</b>. ";
      ssid = real;
      break;
    }
  }
  if (!saveCreds(ssid.c_str(), pass.c_str())) {
    sendPage("<span class=bad>Could not save to flash. Try again.</span>");
    return;
  }
  Serial.printf("[setup] saved Wi-Fi: %s\n", ssid.c_str());
  sendPage("<span class=ok>Saved.</span> " + note + "Connecting to <b>" + esc(ssid.c_str()) +
           "</b>&hellip; reload this page in about 15 s to see the result.");
}

static void handleForget() {
  forgetCreds();
  Serial.println("[setup] Wi-Fi forgotten");
  sendPage("Saved Wi-Fi removed. Enter a new network below.");
}

static void handleScan() {
  WiFi.scanDelete();
  WiFi.scanNetworks(true);  // async
  s_server.sendHeader("Location", "/");
  s_server.send(303);
}

// Phones/PCs probe random URLs to detect a captive portal: send them to the page.
static void handleNotFound() {
  s_server.sendHeader("Location", "http://192.168.4.1/");
  s_server.send(302);
}

// ---------- access point ----------

static void startPortal(const char* why) {
  if (s_active) return;
  WiFi.mode(WIFI_AP_STA);
  // Constant reconnect attempts make the access point hop channels and drop the phone;
  // the cloud task still retries every WIFI_RETRY_MS and right after a save.
  WiFi.setAutoReconnect(false);
  WiFi.softAP(SETUP_AP_SSID, deviceConfigGet().ap_pass);
  s_dns.start(53, "*", WiFi.softAPIP());
  s_server.begin();
  WiFi.scanNetworks(true);
  s_lastRequest = millis();
  s_active = true;
  Serial.printf("[setup] %s: join Wi-Fi \"%s\" and open http://%s\n", why, SETUP_AP_SSID,
                WiFi.softAPIP().toString().c_str());
}

static void stopPortal() {
  if (!s_active) return;
  s_server.stop();
  s_dns.stop();
  WiFi.softAPdisconnect(true);
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  s_active = false;
  Serial.println("[setup] setup page closed (Wi-Fi is working)");
}

static void setupTask(void*) {
  core::HoldDetector boot(BOOT_HOLD_MS);
  const uint32_t started = millis();
  for (;;) {
    uint32_t now = millis();
    bool connected = WiFi.status() == WL_CONNECTED;
    if (connected) s_everConnected = true;

    bool held = boot.update(digitalRead(BOOT_BUTTON_PIN) == LOW, now);
    WifiCreds c;
    bool have = wifiCredsGet(&c);
    if (!s_active && core::setupPortalWanted(have, s_everConnected, core::elapsed(now, started),
                                             WIFI_SETUP_AFTER_MS, held)) {
      startPortal(held ? "BOOT held" : (have ? "Wi-Fi not connecting" : "no Wi-Fi saved"));
    }

    if (s_active) {
      s_dns.processNextRequest();
      s_server.handleClient();
      if (connected && WiFi.softAPgetStationNum() == 0 &&
          core::elapsed(now, s_lastRequest) >= SETUP_IDLE_CLOSE_MS) {
        stopPortal();
      }
    }
    serialConfigPoll();  // settings from the Windows app over USB (P13)
    vTaskDelay(pdMS_TO_TICKS(10));
  }
}

void wifiSetupBegin() {
  pinMode(BOOT_BUTTON_PIN, INPUT_PULLUP);
  WiFi.persistent(false);  // we keep credentials in our own NVS namespace
  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  loadCreds();
  s_server.on("/", HTTP_GET, handleRoot);
  s_server.on("/save", HTTP_POST, handleSave);
  s_server.on("/forget", HTTP_POST, handleForget);
  s_server.on("/scan", HTTP_POST, handleScan);
  s_server.onNotFound(handleNotFound);
  // Core 0 next to the cloud task; the relay/switch loop stays alone on core 1.
  xTaskCreatePinnedToCore(setupTask, "setup", 8192, nullptr, 1, nullptr, 0);
}
