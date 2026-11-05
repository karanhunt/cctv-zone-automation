#pragma once

void switchesBegin();
// Reads all 8 wall switches with 50 ms debounce (FR-E2). Call every loop.
void switchesRead(bool out[8]);
