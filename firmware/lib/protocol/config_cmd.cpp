#include "config_cmd.h"

#include <ArduinoJson.h>
#include <stdio.h>
#include <string.h>

namespace protocol {

static bool copyField(JsonVariantConst v, char* dst, size_t cap, size_t min_len, const char* name,
                      ConfigCommand* out) {
  if (!v.is<const char*>()) {
    snprintf(out->error, sizeof(out->error), "'%s' must be text", name);
    return false;
  }
  const char* s = v.as<const char*>();
  size_t n = strlen(s);
  if (n < min_len || n >= cap) {
    snprintf(out->error, sizeof(out->error), "'%s' must be %u-%u characters", name, (unsigned)min_len,
             (unsigned)(cap - 1));
    return false;
  }
  for (size_t i = 0; i < n; i++) {
    if ((unsigned char)s[i] < 0x20 || s[i] == 0x7F) {
      snprintf(out->error, sizeof(out->error), "'%s' has a control character", name);
      return false;
    }
  }
  memcpy(dst, s, n + 1);
  return true;
}

static const char* const kAllowed[] = {"cmd", "url", "key", "ssid", "pass", "ap_pass"};

bool parseConfigCommand(const char* line, ConfigCommand* out) {
  *out = ConfigCommand();
  JsonDocument doc;
  if (deserializeJson(doc, line) || !doc.is<JsonObjectConst>()) {
    snprintf(out->error, sizeof(out->error), "not a JSON object");
    return false;
  }
  const char* cmd = doc["cmd"] | "";
  if (strcmp(cmd, "info") == 0) {
    out->kind = ConfigCommand::INFO;
    return true;
  }
  if (strcmp(cmd, "reboot") == 0) {
    out->kind = ConfigCommand::REBOOT;
    return true;
  }
  if (strcmp(cmd, "set") != 0) {
    snprintf(out->error, sizeof(out->error), "unknown cmd");
    return false;
  }
  for (JsonPairConst kv : doc.as<JsonObjectConst>()) {
    bool known = false;
    for (const char* a : kAllowed) known = known || strcmp(kv.key().c_str(), a) == 0;
    if (!known) {
      snprintf(out->error, sizeof(out->error), "unknown field '%s'", kv.key().c_str());
      return false;
    }
  }
  bool ok = true;
  if (!doc["url"].isNull()) {
    ok = copyField(doc["url"], out->url, sizeof(out->url), 12, "url", out);
    if (ok && strncmp(out->url, "https://", 8) != 0) {
      snprintf(out->error, sizeof(out->error), "'url' must start with https://");
      ok = false;
    }
    out->has_url = ok;
  }
  if (ok && !doc["key"].isNull()) {
    ok = out->has_key = copyField(doc["key"], out->key, sizeof(out->key), 20, "key", out);
  }
  if (ok && !doc["ssid"].isNull()) {
    ok = copyField(doc["ssid"], out->ssid, sizeof(out->ssid), 1, "ssid", out);
    if (ok && !doc["pass"].isNull()) {
      ok = copyField(doc["pass"], out->pass, sizeof(out->pass), 0, "pass", out);
      size_t n = strlen(out->pass);
      if (ok && n > 0 && n < 8) {
        snprintf(out->error, sizeof(out->error), "Wi-Fi password must be empty or 8-63 characters");
        ok = false;
      }
    }
    out->has_wifi = ok;
  } else if (ok && !doc["pass"].isNull()) {
    snprintf(out->error, sizeof(out->error), "'pass' needs 'ssid'");
    ok = false;
  }
  if (ok && !doc["ap_pass"].isNull()) {
    ok = out->has_ap = copyField(doc["ap_pass"], out->ap_pass, sizeof(out->ap_pass), 8, "ap_pass", out);
  }
  if (ok && !out->has_url && !out->has_key && !out->has_wifi && !out->has_ap) {
    snprintf(out->error, sizeof(out->error), "nothing to set");
    ok = false;
  }
  if (ok) out->kind = ConfigCommand::SET;
  return ok;
}

static size_t finish(JsonDocument& doc, char* out, size_t cap) {
  if (cap < 6) return 0;
  size_t needed = measureJson(doc);
  if (needed + 5 > cap) return 0;
  memcpy(out, "ZC> ", 4);
  return 4 + serializeJson(doc, out + 4, cap - 4);
}

size_t buildInfo(const DeviceInfo& d, char* out, size_t cap) {
  JsonDocument doc;
  doc["ok"] = true;
  doc["fw"] = d.firmware;
  doc["mac"] = d.mac;
  JsonObject w = doc["wifi"].to<JsonObject>();
  w["saved"] = d.saved_ssid;
  w["connected"] = d.wifi_connected;
  w["ip"] = d.ip;
  w["rssi"] = d.rssi;
  JsonObject s = doc["server"].to<JsonObject>();
  s["url"] = d.url;
  s["key_set"] = d.key_set;
  s["last_http"] = d.last_http;
  doc["ap_password"] = d.ap_password;
  return finish(doc, out, cap);
}

size_t buildResult(bool ok, const char* error, char* out, size_t cap) {
  JsonDocument doc;
  doc["ok"] = ok;
  if (!ok) doc["error"] = error;
  return finish(doc, out, cap);
}

}  // namespace protocol
