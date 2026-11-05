// State shared between the main loop (core 1: switches, sensors, relays) and the
// cloud task (core 0: HTTPS). Always access it inside portENTER_CRITICAL(&g_mux).
#pragma once
#include <Arduino.h>

struct SharedState {
  // Written by the loop, read by the cloud task.
  bool manual[8];
  bool actual[8];
  float temperature_c;  // NaN = null
  int co2_ppm;          // -1 = null
  int ldr;              // -1 = null

  // Written by the cloud task, read by the loop.
  bool target[8];       // last good target; all false until the first sync (safe boot)
  bool automation_enabled;
  bool ever_ok;
  uint32_t last_ok_ms;
};

extern SharedState g_state;
extern portMUX_TYPE g_mux;
