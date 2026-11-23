// CCTV Zone Automation — ESP32 relay controller.
//
// Loop (core 1, every few ms, never waits for the network):
//   switches → manual[8];  relay[i] = manual[i] || target[i];  write only changed pins;
//   poll sensors (non-blocking);  status LED.
// Cloud task (core 0): POST esp32-sync every 2 s → target[8]. See cloud.cpp.
#include <Arduino.h>
#include <core.h>
#include <esp_task_wdt.h>
#include <math.h>

#include "cloud.h"
#include "config.h"
#include "device_config.h"
#include "relays.h"
#include "sensors.h"
#include "state.h"
#include "switches.h"
#include "wifi_setup.h"

SharedState g_state;
portMUX_TYPE g_mux = portMUX_INITIALIZER_UNLOCKED;

static uint32_t ledLast = 0;
static bool ledOn = false;

static void updateStatusLed(bool offline, uint32_t now) {
  if (!offline) {
    if (!ledOn) digitalWrite(STATUS_LED_PIN, HIGH);
    ledOn = true;
    return;
  }
  if (core::elapsed(now, ledLast) >= STATUS_BLINK_MS) {
    ledLast = now;
    ledOn = !ledOn;
    digitalWrite(STATUS_LED_PIN, ledOn ? HIGH : LOW);
  }
}

void setup() {
  relaysBegin();  // FIRST: all relays OFF before anything else (rule 7)

  Serial.begin(115200);
  Serial.printf("\n[boot] firmware %s\n", FIRMWARE_VERSION);

  pinMode(STATUS_LED_PIN, OUTPUT);
  digitalWrite(STATUS_LED_PIN, LOW);

  for (int i = 0; i < 8; i++) {
    g_state.manual[i] = g_state.actual[i] = g_state.target[i] = false;
  }
  g_state.temperature_c = NAN;
  g_state.co2_ppm = -1;
  g_state.ldr = -1;
  g_state.automation_enabled = false;
  g_state.ever_ok = false;
  g_state.last_ok_ms = 0;

  switchesBegin();
  sensorsBegin();

  esp_task_wdt_init(WATCHDOG_TIMEOUT_S, true);  // reboot if the loop or sync task hangs
  esp_task_wdt_add(NULL);

  deviceConfigBegin();  // server URL, device key, setup password from NVS (P13)
  wifiSetupBegin();  // loads saved Wi-Fi; opens the setup page if needed (P4.7)
  cloudBegin();
}

void loop() {
  esp_task_wdt_reset();
  uint32_t now = millis();

  bool manual[8];
  switchesRead(manual);

  bool target[8];
  bool everOk;
  uint32_t lastOk;
  portENTER_CRITICAL(&g_mux);
  for (int i = 0; i < 8; i++) target[i] = g_state.target[i];
  everOk = g_state.ever_ok;
  lastOk = g_state.last_ok_ms;
  portEXIT_CRITICAL(&g_mux);

  // Offline: target keeps its last good value (all OFF only if we never synced since boot).
  relaysApply(manual, target);

  sensorsPoll();
  SensorValues s = sensorsLatest();

  bool actual[8];
  relaysState(actual);
  portENTER_CRITICAL(&g_mux);
  for (int i = 0; i < 8; i++) {
    g_state.manual[i] = manual[i];
    g_state.actual[i] = actual[i];
  }
  g_state.temperature_c = s.temperature_c;
  g_state.co2_ppm = s.co2_ppm;
  g_state.ldr = s.ldr;
  portEXIT_CRITICAL(&g_mux);

  updateStatusLed(core::isOffline(everOk, lastOk, now, OFFLINE_AFTER_MS), now);

  vTaskDelay(1);  // yield one tick so the idle task runs; all timing uses millis()
}
