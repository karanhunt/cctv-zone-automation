#include "switches.h"

#include <Arduino.h>
#include <core.h>

#include "config.h"

static core::Debouncer debouncers[8] = {
    core::Debouncer(SWITCH_DEBOUNCE_MS), core::Debouncer(SWITCH_DEBOUNCE_MS),
    core::Debouncer(SWITCH_DEBOUNCE_MS), core::Debouncer(SWITCH_DEBOUNCE_MS),
    core::Debouncer(SWITCH_DEBOUNCE_MS), core::Debouncer(SWITCH_DEBOUNCE_MS),
    core::Debouncer(SWITCH_DEBOUNCE_MS), core::Debouncer(SWITCH_DEBOUNCE_MS)};

void switchesBegin() {
  for (int i = 0; i < 8; i++) {
    // GPIO 34/35/39 have no internal pull-up: they need an external 10 kΩ to 3.3 V.
    pinMode(SWITCH_PINS[i], SWITCH_INTERNAL_PULLUP[i] ? INPUT_PULLUP : INPUT);
  }
}

void switchesRead(bool out[8]) {
  uint32_t now = millis();
  for (int i = 0; i < 8; i++) {
    if (!SWITCH_ENABLED[i]) {  // not wired: never "ON" (a floating pin would force the relay)
      out[i] = false;
      continue;
    }
    bool closed = digitalRead(SWITCH_PINS[i]) == LOW;  // switch to GND = ON
    out[i] = debouncers[i].update(closed, now);
  }
}
