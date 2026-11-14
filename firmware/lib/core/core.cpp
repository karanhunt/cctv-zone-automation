#include "core.h"

namespace core {

RelayBank::RelayBank() {
  for (int i = 0; i < kChannels; i++) state_[i] = false;
}

int RelayBank::apply(const bool manual[kChannels], const bool target[kChannels], bool changed[kChannels]) {
  int n = 0;
  for (int i = 0; i < kChannels; i++) {
    bool want = relayWant(manual[i], target[i]);
    changed[i] = want != state_[i];
    if (changed[i]) {
      state_[i] = want;
      n++;
    }
  }
  return n;
}

bool Debouncer::update(bool raw, uint32_t now_ms) {
  if (!started_) {  // first reading is taken as-is (no 50 ms wait at boot)
    started_ = true;
    stable_ = candidate_ = raw;
    candidate_since_ = now_ms;
    return stable_;
  }
  if (raw != candidate_) {
    candidate_ = raw;
    candidate_since_ = now_ms;
  } else if (candidate_ != stable_ && elapsed(now_ms, candidate_since_) >= debounce_ms_) {
    stable_ = candidate_;
  }
  return stable_;
}

bool isOffline(bool ever_ok, uint32_t last_ok_ms, uint32_t now_ms, uint32_t timeout_ms) {
  if (!ever_ok) return true;
  return elapsed(now_ms, last_ok_ms) >= timeout_ms;
}

bool ds18b20Valid(float c) {
  if (c != c) return false;            // NaN
  if (c <= -127.0f) return false;      // DEVICE_DISCONNECTED_C
  if (c == 85.0f) return false;        // power-on reset value
  return c >= -40.0f && c <= 125.0f;
}

const uint8_t kMhz19ReadCmd[9] = {0xFF, 0x01, 0x86, 0x00, 0x00, 0x00, 0x00, 0x00, 0x79};

uint8_t mhz19Checksum(const uint8_t f[9]) {
  uint8_t sum = 0;
  for (int i = 1; i < 8; i++) sum += f[i];
  return (uint8_t)(0xFF - sum + 1);
}

bool mhz19Parse(const uint8_t f[9], int* ppm) {
  if (f[0] != 0xFF || f[1] != 0x86) return false;
  if (mhz19Checksum(f) != f[8]) return false;
  int v = (int)f[2] * 256 + (int)f[3];
  if (v <= 0 || v > 10000) return false;
  *ppm = v;
  return true;
}

int averageAdc(const int* samples, size_t n) {
  if (n == 0) return -1;
  long sum = 0;
  for (size_t i = 0; i < n; i++) sum += samples[i];
  long avg = (sum + (long)n / 2) / (long)n;
  if (avg < 0) avg = 0;
  if (avg > 4095) avg = 4095;
  return (int)avg;
}

// ---- Wi-Fi setup page

static size_t cstrLen(const char* s) {
  size_t n = 0;
  while (s && s[n]) n++;
  return n;
}

bool wifiSsidValid(const char* ssid) {
  size_t n = cstrLen(ssid);
  return n >= 1 && n <= 32;
}

bool wifiPasswordValid(const char* pass) {
  size_t n = cstrLen(pass);
  if (n == 0) return true;  // open network
  if (n < 8 || n > 63) return false;
  for (size_t i = 0; i < n; i++) {
    if (pass[i] < 0x20 || pass[i] > 0x7E) return false;
  }
  return true;
}

bool wifiSsidIsPlaceholder(const char* ssid) {
  const char* ph = "your-wifi-name";
  if (cstrLen(ssid) == 0) return true;
  for (size_t i = 0;; i++) {
    if (ssid[i] != ph[i]) return false;
    if (ssid[i] == 0) return true;
  }
}

bool setupPortalWanted(bool have_creds, bool ever_connected, uint32_t since_boot_ms,
                       uint32_t no_wifi_after_ms, bool button_held) {
  if (button_held || !have_creds) return true;
  return !ever_connected && since_boot_ms >= no_wifi_after_ms;
}

bool HoldDetector::update(bool pressed, uint32_t now_ms) {
  if (!pressed) {
    down_ = false;
    fired_ = false;
    return false;
  }
  if (!down_) {
    down_ = true;
    since_ = now_ms;
  }
  if (!fired_ && elapsed(now_ms, since_) >= hold_ms_) {
    fired_ = true;
    return true;
  }
  return false;
}

bool htmlEscape(const char* in, char* out, size_t out_size) {
  if (out_size == 0) return false;
  size_t o = 0;
  for (size_t i = 0; in && in[i]; i++) {
    const char* rep = nullptr;
    switch (in[i]) {
      case '&': rep = "&amp;"; break;
      case '<': rep = "&lt;"; break;
      case '>': rep = "&gt;"; break;
      case '"': rep = "&quot;"; break;
      case '\'': rep = "&#39;"; break;
      default: break;
    }
    char one[2] = {in[i], 0};
    const char* piece = rep ? rep : one;
    size_t len = cstrLen(piece);
    if (o + len >= out_size) {
      out[o] = 0;
      return false;
    }
    for (size_t k = 0; k < len; k++) out[o++] = piece[k];
  }
  out[o] = 0;
  return true;
}

}  // namespace core
