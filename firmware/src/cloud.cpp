// P3.2 / P4.6 — HTTPS sync with esp32-sync (PRD §12, FR-E4, FR-E7).
#include "cloud.h"

#include <Arduino.h>
#include <HTTPClient.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <core.h>
#include <esp_task_wdt.h>
#include <protocol.h>

#include "config.h"
#include "root_ca.h"
#include "state.h"
#include "device_config.h"
#include "wifi_setup.h"

static WiFiClientSecure tls;
static uint32_t wifiDownSince = 0;
static uint32_t seenCredsVersion = 0;
static volatile int lastHttpCode = 0;  // 0 = no attempt yet; <0 = network/TLS error

static volatile int lastReason = 0;  // last disconnect reason (wifi_err_reason_t)
static bool notFound[2] = {false, false};  // [0] saved, [1] built-in: last try was "network not found"
static bool useFallback = false;     // alternate saved <-> built-in network on failure
static char trying[33] = "";

int cloudLastHttpCode() { return lastHttpCode; }
int cloudWifiLastReason() { return lastReason; }
String cloudWifiTrying() { return String(trying); }

static void onWifiEvent(WiFiEvent_t event, WiFiEventInfo_t info) {
  if (event == ARDUINO_EVENT_WIFI_STA_DISCONNECTED) {
    int r = info.wifi_sta_disconnected.reason;
    if (r == 201) notFound[useFallback ? 1 : 0] = true;
    if (r != lastReason) Serial.printf("[wifi] %s: %s (reason %d)\n", trying, core::wifiReasonText(r), r);
    lastReason = r;
  } else if (event == ARDUINO_EVENT_WIFI_STA_GOT_IP) {
    lastReason = 0;
    Serial.printf("[wifi] connected to %s, IP %s\n", trying, WiFi.localIP().toString().c_str());
  }
}

// Saved network (setup page, NVS) first; the built-in one from secrets.h as a fallback.
static bool beginWifi() {
  WifiCreds c;
  bool have = useFallback ? wifiFallbackGet(&c) : wifiCredsGet(&c);
  if (!have) {
    useFallback = !useFallback;
    have = useFallback ? wifiFallbackGet(&c) : wifiCredsGet(&c);
  }
  if (!have) {
    trying[0] = 0;
    return false;
  }
  if (notFound[useFallback ? 1 : 0]) {
    // Typed name not seen last time: look for the same name with other case/apostrophe.
    notFound[useFallback ? 1 : 0] = false;
    int n = WiFi.scanNetworks();  // blocking ~2-4 s, on core 0 only
    for (int i = 0; i < n; i++) {
      String real = WiFi.SSID(i);
      if (real == c.ssid) break;
      if (core::ssidLooseEqual(c.ssid, real.c_str())) {
        Serial.printf("[wifi] using the exact name \"%s\" for \"%s\"\n", real.c_str(), c.ssid);
        strncpy(c.ssid, real.c_str(), sizeof(c.ssid) - 1);
        break;
      }
    }
    if (n >= 0) WiFi.scanDelete();
  }
  strncpy(trying, c.ssid, sizeof(trying) - 1);
  lastReason = 0;
  Serial.printf("[wifi] connecting to %s%s\n", c.ssid, useFallback ? " (built-in fallback)" : "");
  WiFi.begin(c.ssid, c.pass[0] ? c.pass : nullptr);
  return true;
}

static void ensureWifi() {
  uint32_t now = millis();
  uint32_t v = wifiCredsVersion();
  if (v != seenCredsVersion) {  // saved or forgotten on the setup page → use the new one
    seenCredsVersion = v;
    WiFi.disconnect(false);     // station only; the setup access point stays up
    useFallback = false;        // try the newly saved network first
    wifiDownSince = now;
    beginWifi();
    return;
  }
  if (WiFi.status() == WL_CONNECTED) {
    wifiDownSince = 0;
    return;
  }
  if (wifiDownSince == 0) {
    wifiDownSince = now;
    beginWifi();
    return;
  }
  // Auto-reconnect usually handles it; if not, start over every WIFI_RETRY_MS.
  if (core::elapsed(now, wifiDownSince) >= WIFI_RETRY_MS) {
    Serial.println("[wifi] still down, trying the other network");
    WiFi.disconnect(false);
    useFallback = !useFallback;
    beginWifi();
    wifiDownSince = now;
  }
}

static void syncOnce() {
  protocol::Report r;
  r.firmware = FIRMWARE_VERSION;
  portENTER_CRITICAL(&g_mux);
  for (int i = 0; i < 8; i++) {
    r.manual[i] = g_state.manual[i];
    r.actual[i] = g_state.actual[i];
  }
  r.temperature_c = g_state.temperature_c;
  r.co2_ppm = g_state.co2_ppm;
  r.ldr = g_state.ldr;
  portEXIT_CRITICAL(&g_mux);
  r.rssi = WiFi.RSSI();

  DeviceConfig cfg = deviceConfigGet();  // set from the Windows app (P13); may change any time
  if (!cfg.url[0] || !cfg.key[0]) {
    lastHttpCode = -100;  // not configured yet
    return;
  }
  static char url[160];
  snprintf(url, sizeof(url), "%s/functions/v1/esp32-sync", cfg.url);

  static char body[512];
  size_t len = protocol::buildRequest(r, body, sizeof(body));
  if (len == 0) {
    Serial.println("[sync] request too large");
    return;
  }

  HTTPClient http;
  http.setReuse(true);  // keep the TLS session between polls
  http.setTimeout(HTTP_TIMEOUT_MS);
  http.setConnectTimeout(HTTP_TIMEOUT_MS);
  if (!http.begin(tls, url)) {
    Serial.println("[sync] begin failed");
    return;
  }
  http.addHeader("content-type", "application/json");
  http.addHeader("x-device-key", cfg.key);
  int code = http.POST((uint8_t*)body, len);
  lastHttpCode = code;
  if (code != 200) {
    // 401 = wrong key, 400 = bad body, <0 = network/TLS error. Keep the last target.
    Serial.printf("[sync] HTTP %d\n", code);
    http.end();
    return;
  }
  String resp = http.getString();
  http.end();

  bool target[8];
  bool automation = false;
  if (!protocol::parseResponse(resp.c_str(), resp.length(), target, &automation)) {
    Serial.println("[sync] bad response");
    return;
  }
  portENTER_CRITICAL(&g_mux);
  for (int i = 0; i < 8; i++) g_state.target[i] = target[i];
  g_state.automation_enabled = automation;
  g_state.ever_ok = true;
  g_state.last_ok_ms = millis();
  portEXIT_CRITICAL(&g_mux);
}

static void cloudTask(void*) {
  esp_task_wdt_add(NULL);
  TickType_t last = xTaskGetTickCount();
  for (;;) {
    esp_task_wdt_reset();
    ensureWifi();
    if (WiFi.status() == WL_CONNECTED) syncOnce();
    esp_task_wdt_reset();
    vTaskDelayUntil(&last, pdMS_TO_TICKS(SYNC_INTERVAL_MS));
    // If a sync took longer than the interval, don't try to "catch up".
    if ((int32_t)(xTaskGetTickCount() - last) > 0) last = xTaskGetTickCount();
  }
}

void cloudBegin() {
  tls.setCACert(ROOT_CA_PEM);  // certificate validation (PRD §13.4)
  // Wi-Fi mode and credentials are set up by wifiSetupBegin(), which runs first.
  WiFi.onEvent(onWifiEvent);
  seenCredsVersion = wifiCredsVersion();
  beginWifi();
  wifiDownSince = millis();
  // Core 0, below the Wi-Fi stack's priority; the Arduino loop runs on core 1.
  xTaskCreatePinnedToCore(cloudTask, "cloud", 8192, nullptr, 1, nullptr, 0);
}
