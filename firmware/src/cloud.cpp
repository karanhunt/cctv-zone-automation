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
#include "wifi_setup.h"

#if __has_include("secrets.h")
#include "secrets.h"
#else
#error "Missing include/secrets.h — copy include/secrets.example.h to include/secrets.h and fill it in."
#endif

static const char* kUrl = SUPABASE_URL "/functions/v1/esp32-sync";

static WiFiClientSecure tls;
static uint32_t wifiDownSince = 0;
static uint32_t seenCredsVersion = 0;
static volatile int lastHttpCode = 0;  // 0 = no attempt yet; <0 = network/TLS error

int cloudLastHttpCode() { return lastHttpCode; }

// Wi-Fi name/password come from the setup page (saved in NVS), see wifi_setup.h.
static bool beginWifi() {
  WifiCreds c;
  if (!wifiCredsGet(&c)) return false;
  WiFi.begin(c.ssid, c.pass[0] ? c.pass : nullptr);
  return true;
}

static void ensureWifi() {
  uint32_t now = millis();
  uint32_t v = wifiCredsVersion();
  if (v != seenCredsVersion) {  // saved or forgotten on the setup page → use the new one
    seenCredsVersion = v;
    WiFi.disconnect(false);     // station only; the setup access point stays up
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
    Serial.println("[wifi] still down, reconnecting");
    WiFi.disconnect(false);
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
  if (!http.begin(tls, kUrl)) {
    Serial.println("[sync] begin failed");
    return;
  }
  http.addHeader("content-type", "application/json");
  http.addHeader("x-device-key", ESP32_DEVICE_KEY);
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
  seenCredsVersion = wifiCredsVersion();
  beginWifi();
  wifiDownSince = millis();
  // Core 0, below the Wi-Fi stack's priority; the Arduino loop runs on core 1.
  xTaskCreatePinnedToCore(cloudTask, "cloud", 8192, nullptr, 1, nullptr, 0);
}
