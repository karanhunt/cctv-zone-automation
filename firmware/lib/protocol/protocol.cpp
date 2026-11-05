#include "protocol.h"

#include <ArduinoJson.h>
#include <math.h>

namespace protocol {

size_t buildRequest(const Report& r, char* out, size_t cap) {
  JsonDocument doc;
  doc["firmware"] = r.firmware;
  if (isnan(r.temperature_c)) {
    doc["temperature_c"] = nullptr;
  } else {
    doc["temperature_c"] = roundf(r.temperature_c * 100.0f) / 100.0f;
  }
  if (r.co2_ppm < 0) doc["co2_ppm"] = nullptr; else doc["co2_ppm"] = r.co2_ppm;
  if (r.ldr < 0) doc["ldr"] = nullptr; else doc["ldr"] = r.ldr;
  JsonArray manual = doc["manual"].to<JsonArray>();
  JsonArray actual = doc["actual"].to<JsonArray>();
  for (int i = 0; i < kChannels; i++) {
    manual.add(r.manual[i]);
    actual.add(r.actual[i]);
  }
  if (r.rssi >= 0) doc["rssi"] = nullptr; else doc["rssi"] = r.rssi;

  size_t needed = measureJson(doc);
  if (needed + 1 > cap) return 0;
  return serializeJson(doc, out, cap);
}

bool parseResponse(const char* body, size_t len, bool target[kChannels], bool* automation_enabled) {
  JsonDocument doc;
  if (deserializeJson(doc, body, len)) return false;
  JsonVariantConst t = doc["target"];
  JsonVariantConst a = doc["automation_enabled"];
  if (!t.is<JsonArrayConst>() || !a.is<bool>()) return false;
  JsonArrayConst arr = t.as<JsonArrayConst>();
  if (arr.size() != (size_t)kChannels) return false;
  bool tmp[kChannels];
  int i = 0;
  for (JsonVariantConst v : arr) {
    if (!v.is<bool>()) return false;
    tmp[i++] = v.as<bool>();
  }
  for (i = 0; i < kChannels; i++) target[i] = tmp[i];
  *automation_enabled = a.as<bool>();
  return true;
}

}  // namespace protocol
