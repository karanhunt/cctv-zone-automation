// esp32-sync JSON (PRD §12). Uses ArduinoJson; no Arduino calls, so it is native-testable.
#pragma once
#include <stddef.h>

namespace protocol {

constexpr int kChannels = 8;

struct Report {
  const char* firmware;
  float temperature_c;  // NaN  = null
  int co2_ppm;          // -1   = null
  int ldr;              // -1   = null
  bool manual[kChannels];
  bool actual[kChannels];
  int rssi;             // 0 or positive = null (not connected)
};

// Writes the request body into out (NUL-terminated). Returns length, or 0 if it didn't fit.
size_t buildRequest(const Report& r, char* out, size_t cap);

// Parses {"automation_enabled": bool, "target": [8 bools]}. Returns false (and leaves the
// outputs untouched) for anything else — the caller then keeps the last target (FR-E7).
bool parseResponse(const char* body, size_t len, bool target[kChannels], bool* automation_enabled);

}  // namespace protocol
