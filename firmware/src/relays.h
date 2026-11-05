#pragma once

// Call FIRST in setup(): sets every relay pin to its OFF level before enabling
// the output, so nothing clicks at power-up (rule 7, FR-E1).
void relaysBegin();

// relay[i] = manual[i] || target[i]. Writes only the pins whose value changed (rule 3).
// Returns the number of pins written.
int relaysApply(const bool manual[8], const bool target[8]);

// Current output state (what the pins are set to) — reported as `actual`.
void relaysState(bool out[8]);
