#pragma once

struct SensorValues {
  float temperature_c;  // NaN = null
  int co2_ppm;          // -1 = null
  int ldr;              // -1 = null
};

void sensorsBegin();
// Non-blocking; call every loop. Each sensor is read about every 2 s (FR-E3).
void sensorsPoll();
SensorValues sensorsLatest();
