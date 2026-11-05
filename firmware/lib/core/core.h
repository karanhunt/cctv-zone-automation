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

}  // namespace core
