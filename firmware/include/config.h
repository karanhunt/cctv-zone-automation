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

// ---- Watchdog: reboot if the loop or the sync task hangs
#define WATCHDOG_TIMEOUT_S 20
