// Pins and intervals (PRD §4, plan P0.2 pin map). Credentials live in secrets.h.
#pragma once
#include <stdint.h>

#define FIRMWARE_VERSION "1.0.0"

// ---- Relays (channel 1..8 → index 0..7). Ch 1–4 fans (zones A–D), 5–8 lights (A–D).
static const uint8_t RELAY_PINS[8] = {18, 19, 21, 22, 23, 25, 26, 27};
// Most opto-isolated modules switch ON when IN is LOW. Confirm on the bench (PRD Q2).
#define RELAY_ACTIVE_LOW 1

// ---- Wall switches (switch to GND = ON). 34/35/39 are input-only: external 10 kΩ pull-up.
static const uint8_t SWITCH_PINS[8] = {13, 14, 32, 33, 34, 35, 39, 5};
static const bool SWITCH_INTERNAL_PULLUP[8] = {true, true, true, true, false, false, false, true};
#define SWITCH_DEBOUNCE_MS 50
// Which wall-switch inputs are wired. An unwired input on GPIO 34/35/39 floats and reads as
// "switch ON", forcing that relay on (rule 2) — so it must be disabled until its switch and
// 10 kΩ pull-up are fitted. Set a channel to true once its switch is wired. (Found 2026-11-23.)
static const bool SWITCH_ENABLED[8] = {true, true, true, true, false, false, false, true};

// ---- Sensors
#define DS18B20_PIN 4
#define MHZ19_RX_PIN 16           // ESP32 RX  ← sensor TX
#define MHZ19_TX_PIN 17           // ESP32 TX  → sensor RX
#define MHZ19_WARMUP_MS (3UL * 60UL * 1000UL)
#define MHZ19_RESPONSE_TIMEOUT_MS 500
#define LDR_PIN 36                // ADC1 only (ADC2 does not work with Wi-Fi)
#define LDR_SAMPLES 10
#define SENSOR_INTERVAL_MS 2000
#define DS18B20_CONVERSION_MS 800 // 12-bit conversion takes up to 750 ms

// ---- Status LED: steady ON = synced; blinking = offline
#define STATUS_LED_PIN 2
#define STATUS_BLINK_MS 500

// ---- Cloud
#define SYNC_INTERVAL_MS 2000
#define HTTP_TIMEOUT_MS 5000
#define OFFLINE_AFTER_MS 30000    // FR-E7: no successful sync for 30 s → offline
#define WIFI_RETRY_MS 30000       // force a fresh Wi-Fi connect if down this long

// ---- Wi-Fi setup page (P4.7, see src/wifi_setup.h)
#define SETUP_AP_SSID "ZoneControl-Setup"
#define BOOT_BUTTON_PIN 0               // the board's BOOT button (LOW when pressed)
#define BOOT_HOLD_MS 3000               // hold BOOT this long to open the setup page
#define WIFI_SETUP_AFTER_MS 120000UL    // saved Wi-Fi not connected 2 min after boot → open it
#define SETUP_IDLE_CLOSE_MS 180000UL    // close once connected and the page is idle 3 min

// ---- Watchdog: reboot if the loop or the sync task hangs
#define WATCHDOG_TIMEOUT_S 20
