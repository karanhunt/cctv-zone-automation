#pragma once
#include <Arduino.h>

// Starts the sync task on core 0: Wi-Fi (auto-reconnect) + POST esp32-sync every 2 s.
// HTTPS can block for seconds, so it runs apart from the main loop — wall switches
// never wait for the network (rule 2, FR-E6).
void cloudBegin();

// Last HTTP status from esp32-sync (0 = none yet, <0 = network/TLS error). For the setup page.
int cloudLastHttpCode();

// Wi-Fi status for the setup page: last disconnect reason (0 = none) and the network being tried.
int cloudWifiLastReason();
String cloudWifiTrying();
