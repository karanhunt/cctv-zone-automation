#pragma once

// Starts the sync task on core 0: Wi-Fi (auto-reconnect) + POST esp32-sync every 2 s.
// HTTPS can block for seconds, so it runs apart from the main loop — wall switches
// never wait for the network (rule 2, FR-E6).
void cloudBegin();
