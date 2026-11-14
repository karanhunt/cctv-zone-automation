// Pure firmware logic: no Arduino calls, so it runs in `pio test -e native` (P4.2).
#pragma once
#include <stddef.h>
#include <stdint.h>

namespace core {

constexpr int kChannels = 8;

// ---- Relay priority (PRD §8.1, rule 2): wall switch ON always wins.
inline bool relayWant(bool manual, bool target) { return manual || target; }

// Tracks what each relay pin is currently set to, so a pin is only written when
// its value changes (rule 3, T17). Starts all OFF (safe boot, rule 7).
class RelayBank {
 public:
  RelayBank();
  // Computes manual[i] || target[i]. Fills `changed` with the channels whose output
  // must be written and returns how many there are. `state()` is updated.
  int apply(const bool manual[kChannels], const bool target[kChannels], bool changed[kChannels]);
  const bool* state() const { return state_; }

 private:
  bool state_[kChannels];
};

// ---- Debounce (FR-E2): the output changes only after the raw input has been
// stable for `debounce_ms`. Wrap-safe with millis().
class Debouncer {
 public:
  explicit Debouncer(uint32_t debounce_ms = 50) : debounce_ms_(debounce_ms) {}
  bool update(bool raw, uint32_t now_ms);
  bool value() const { return stable_; }

 private:
  uint32_t debounce_ms_;
  bool stable_ = false;
  bool candidate_ = false;
  uint32_t candidate_since_ = 0;
  bool started_ = false;
};

// ---- Offline detection (FR-E7)
inline uint32_t elapsed(uint32_t now_ms, uint32_t since_ms) { return now_ms - since_ms; }  // wrap-safe
bool isOffline(bool ever_ok, uint32_t last_ok_ms, uint32_t now_ms, uint32_t timeout_ms);

// ---- Sensors (FR-E3). Invalid readings become "null" (NaN / -1).
// DS18B20: -127 = disconnected, 85.0 = power-on reset value (never a real classroom reading).
bool ds18b20Valid(float celsius);

// MH-Z19B UART protocol: 9-byte frames.
extern const uint8_t kMhz19ReadCmd[9];
uint8_t mhz19Checksum(const uint8_t frame[9]);
// Returns true and sets *ppm for a valid "read CO2" response.
bool mhz19Parse(const uint8_t frame[9], int* ppm);

// Average of ADC samples, clamped to 0..4095.
int averageAdc(const int* samples, size_t n);

// ---- Wi-Fi setup page (P4.7)
// SSID: 1..32 bytes. Password: "" (open network) or 8..63 printable ASCII (WPA2 rule).
bool wifiSsidValid(const char* ssid);
bool wifiPasswordValid(const char* pass);
// The value shipped in secrets.example.h counts as "not set".
bool wifiSsidIsPlaceholder(const char* ssid);

// Open the setup access point when there is nothing to connect to, when saved Wi-Fi has
// not connected within `no_wifi_after_ms` of boot, or when the BOOT button was held.
bool setupPortalWanted(bool have_creds, bool ever_connected, uint32_t since_boot_ms,
                       uint32_t no_wifi_after_ms, bool button_held);

// Reports true once when the button has been held down for `hold_ms` (wrap-safe).
class HoldDetector {
 public:
  explicit HoldDetector(uint32_t hold_ms) : hold_ms_(hold_ms) {}
  bool update(bool pressed, uint32_t now_ms);

 private:
  uint32_t hold_ms_;
  bool down_ = false;
  bool fired_ = false;
  uint32_t since_ = 0;
};

// Wi-Fi names typed by hand often differ from the real one only in case, spaces at the
// ends, or a straight vs curly apostrophe (iPhone: a curly apostrophe, U+2019). True if a and b
// are the same name apart from that.
bool ssidLooseEqual(const char* a, const char* b);

// Plain-language text for an ESP-IDF Wi-Fi disconnect reason (wifi_err_reason_t).
const char* wifiReasonText(int reason);

// Escapes & < > " ' for HTML (SSIDs from nearby networks are untrusted text).
// Writes a NUL-terminated string; returns false if `out` was too small (output is cut).
bool htmlEscape(const char* in, char* out, size_t out_size);

}  // namespace core
