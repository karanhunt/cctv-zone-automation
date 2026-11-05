#include "relays.h"

#include <Arduino.h>
#include <core.h>

#include "config.h"

static core::RelayBank bank;

static inline uint8_t levelFor(bool on) {
#if RELAY_ACTIVE_LOW
  return on ? LOW : HIGH;
#else
  return on ? HIGH : LOW;
#endif
}

void relaysBegin() {
  for (int i = 0; i < 8; i++) {
    digitalWrite(RELAY_PINS[i], levelFor(false));  // level first …
    pinMode(RELAY_PINS[i], OUTPUT);                // … then enable the output
    digitalWrite(RELAY_PINS[i], levelFor(false));
  }
}

int relaysApply(const bool manual[8], const bool target[8]) {
  bool changed[8];
  int n = bank.apply(manual, target, changed);
  if (n == 0) return 0;
  const bool* s = bank.state();
  for (int i = 0; i < 8; i++) {
    if (changed[i]) digitalWrite(RELAY_PINS[i], levelFor(s[i]));
  }
  return n;
}

void relaysState(bool out[8]) {
  const bool* s = bank.state();
  for (int i = 0; i < 8; i++) out[i] = s[i];
}
