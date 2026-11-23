// P13 — USB settings commands from the Windows app. One JSON object per line over the
// USB serial port, answered with one line "ZC> {...}":
//   {"cmd":"info"}
//   {"cmd":"set","url":"https://x.supabase.co","key":"...","ssid":"...","pass":"...","ap_pass":"..."}
//      (any subset of the fields; all are checked before anything is saved)
//   {"cmd":"reboot"}
// No Arduino calls, so it is native-testable.
#pragma once
#include <stddef.h>

namespace protocol {

struct ConfigCommand {
  enum Kind { INVALID, INFO, SET, REBOOT } kind = INVALID;
  bool has_url = false, has_key = false, has_wifi = false, has_ap = false;
  char url[128] = "";
  char key[80] = "";
  char ssid[33] = "";
  char pass[64] = "";
  char ap_pass[64] = "";
  char error[96] = "";
};

// Parses and validates one line. Returns false with `error` set if it is not acceptable.
bool parseConfigCommand(const char* line, ConfigCommand* out);

struct DeviceInfo {
  const char* firmware;
  const char* mac;
  const char* saved_ssid;   // "" = none
  bool wifi_connected;
  const char* ip;
  int rssi;
  const char* url;          // "" = not set
  bool key_set;             // the key itself is never sent back
  int last_http;            // 0 = no sync yet, <0 = network error, -100 = not configured
  const char* ap_password;  // setup network password (local only, shown in the app)
};

// "ZC> {...}" answer for {"cmd":"info"}. Returns length or 0 if it didn't fit.
size_t buildInfo(const DeviceInfo& d, char* out, size_t cap);

// "ZC> {"ok":false,"error":"..."}" or "ZC> {"ok":true}".
size_t buildResult(bool ok, const char* error, char* out, size_t cap);

}  // namespace protocol
