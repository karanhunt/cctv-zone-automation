// P13 — Settings stored in the ESP32 (NVS), so one generic firmware works everywhere.
//
// The Windows app (tab "ESP32") sends them over the USB cable (see lib/protocol/config_cmd.h):
// Supabase project URL, ESP32 device key, Wi-Fi, setup-network password. A developer build
// may still have secrets.h — its values are used only until settings are saved.
#pragma once
#include <stdint.h>

struct DeviceConfig {
  char url[128];     // https://<ref>.supabase.co ("" = not set)
  char key[80];      // ESP32 device key ("" = not set)
  char ap_pass[64];  // password of the "ZoneControl-Setup" network
};

void deviceConfigBegin();               // load from NVS (call before wifiSetupBegin/cloudBegin)
DeviceConfig deviceConfigGet();         // thread-safe copy
bool deviceConfigReady();               // url and key are set
uint32_t deviceConfigVersion();         // increments on every change

// Reads USB serial lines and answers settings commands. Call often from a non-relay task.
void serialConfigPoll();
