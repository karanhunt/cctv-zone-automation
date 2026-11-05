// DS18B20 (P4.3), MH-Z19B (P4.4), LDR (P4.5). Everything is non-blocking: no delay(),
// so the wall switches stay responsive. A failed sensor reports null (rule 5 → fallbacks).
#include "sensors.h"

#include <Arduino.h>
#include <DallasTemperature.h>
#include <OneWire.h>
#include <core.h>
#include <math.h>

#include "config.h"

static OneWire oneWire(DS18B20_PIN);
static DallasTemperature ds(&oneWire);
static HardwareSerial& co2Serial = Serial2;

static SensorValues latest = {NAN, -1, -1};

// DS18B20 state
static bool dsRequested = false;
static uint32_t dsRequestedAt = 0;
static uint32_t dsLastCycle = 0;

// MH-Z19B state
static uint32_t co2LastCmd = 0;
static bool co2Waiting = false;
static uint8_t co2Buf[9];
static uint8_t co2Len = 0;
static uint32_t bootMs = 0;

// LDR
static uint32_t ldrLast = 0;

void sensorsBegin() {
  bootMs = millis();
  ds.begin();
  ds.setResolution(12);
  ds.setWaitForConversion(false);  // async: request, then read ~750 ms later
  co2Serial.begin(9600, SERIAL_8N1, MHZ19_RX_PIN, MHZ19_TX_PIN);
  analogSetPinAttenuation(LDR_PIN, ADC_11db);  // full 0–3.3 V range
}

static void pollTemperature(uint32_t now) {
  if (!dsRequested && core::elapsed(now, dsLastCycle) >= SENSOR_INTERVAL_MS) {
    dsLastCycle = now;
    ds.requestTemperatures();
    dsRequested = true;
    dsRequestedAt = now;
  } else if (dsRequested && core::elapsed(now, dsRequestedAt) >= DS18B20_CONVERSION_MS) {
    dsRequested = false;
    float c = ds.getTempCByIndex(0);
    latest.temperature_c = core::ds18b20Valid(c) ? c : NAN;
  }
}

static void pollCo2(uint32_t now) {
  // Collect response bytes as they arrive.
  while (co2Serial.available()) {
    uint8_t b = (uint8_t)co2Serial.read();
    if (co2Len == 0 && b != 0xFF) continue;  // resync on frame start
    co2Buf[co2Len++] = b;
    if (co2Len == 9) {
      int ppm;
      bool ok = core::mhz19Parse(co2Buf, &ppm);
      bool warm = core::elapsed(now, bootMs) >= MHZ19_WARMUP_MS;
      latest.co2_ppm = (ok && warm) ? ppm : -1;  // warm-up readings are not trusted
      co2Len = 0;
      co2Waiting = false;
    }
  }
  if (co2Waiting && core::elapsed(now, co2LastCmd) >= MHZ19_RESPONSE_TIMEOUT_MS) {
    latest.co2_ppm = -1;  // timeout → null
    co2Waiting = false;
    co2Len = 0;
  }
  if (!co2Waiting && core::elapsed(now, co2LastCmd) >= SENSOR_INTERVAL_MS) {
    while (co2Serial.available()) co2Serial.read();  // drop stale bytes
    co2Len = 0;
    co2Serial.write(core::kMhz19ReadCmd, 9);
    co2LastCmd = now;
    co2Waiting = true;
  }
}

static void pollLdr(uint32_t now) {
  if (core::elapsed(now, ldrLast) < SENSOR_INTERVAL_MS) return;
  ldrLast = now;
  int samples[LDR_SAMPLES];
  for (int i = 0; i < LDR_SAMPLES; i++) samples[i] = analogRead(LDR_PIN);  // ~10 µs each
  // Divider wired so that higher = brighter (PRD §8.3).
  latest.ldr = core::averageAdc(samples, LDR_SAMPLES);
}

void sensorsPoll() {
  uint32_t now = millis();
  pollTemperature(now);
  pollCo2(now);
  pollLdr(now);
}

SensorValues sensorsLatest() { return latest; }
