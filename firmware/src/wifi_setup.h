// P4.7 — Wi-Fi setup page ("admin panel").
//
// The Wi-Fi name/password are saved in the ESP32's flash (NVS), not in secrets.h, so the
// board can be moved to another network without re-flashing. The setup page is served by
// the ESP32 itself on its own access point "ZoneControl-Setup" (WPA2, password
// SETUP_AP_PASSWORD from secrets.h) at http://192.168.4.1. It opens when:
//   - no Wi-Fi is saved, or
//   - saved Wi-Fi has not connected within WIFI_SETUP_AFTER_MS of boot, or
//   - the BOOT button is held for BOOT_HOLD_MS.
// It closes by itself once Wi-Fi is connected and the page has been idle for
// SETUP_IDLE_CLOSE_MS. Runs in its own task on core 0 — the switch/relay loop on core 1
// never waits for it (rule 2).
#pragma once
#include <stdint.h>

struct WifiCreds {
  char ssid[33];
  char pass[64];
};

// Loads saved Wi-Fi (falls back to WIFI_SSID in secrets.h if set) and starts the setup task.
void wifiSetupBegin();

// Copies the Wi-Fi to use; false if none is saved.
bool wifiCredsGet(WifiCreds* out);

// The fallback network built into the firmware (WIFI_SSID in secrets.h), if it is set and
// differs from the saved one. The cloud task alternates between the two when one fails.
bool wifiFallbackGet(WifiCreds* out);

// Saves a Wi-Fi network (from the Windows app over USB, P13). False if invalid or not saved.
bool wifiCredsSave(const char* ssid, const char* pass);

// Increments whenever Wi-Fi is saved or forgotten, so the cloud task can reconnect.
uint32_t wifiCredsVersion();

// True while the setup access point is on.
bool wifiSetupActive();
