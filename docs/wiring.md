# Wiring — ESP32 relay controller

Pin map used by `firmware/include/config.h` (plan P0.2). Change both together.

| Function | ESP32 GPIO | Notes |
|---|---|---|
| Relay 1 – Fan 1 (zone A) | 18 | output |
| Relay 2 – Fan 2 (zone B) | 19 | output |
| Relay 3 – Fan 3 (zone C) | 21 | output |
| Relay 4 – Fan 4 (zone D) | 22 | output |
| Relay 5 – Light 1 (zone A) | 23 | output |
| Relay 6 – Light 2 (zone B) | 25 | output |
| Relay 7 – Light 3 (zone C) | 26 | output |
| Relay 8 – Light 4 (zone D) | 27 | output |
| MH-Z19B CO₂ | RX 16 ← sensor TX, TX 17 → sensor RX | UART2, 9600 baud, **5 V** supply |
| DS18B20 temperature | 4 | **4.7 kΩ pull-up to 3.3 V** |
| LDR | 36 | ADC1. Divider wired so **higher = brighter** (LDR to 3.3 V, resistor to GND) |
| Wall switches 1–4 | 13, 14, 32, 33 | internal pull-up; switch to GND |
| Wall switches 5–7 | 34, 35, 39 | input-only pins: **external 10 kΩ pull-up to 3.3 V**; switch to GND |
| Wall switch 8 | 5 | internal pull-up; switch to GND |
| Status LED | 2 | on-board LED. Steady = synced, blinking = offline |

Wall switch *n* forces relay *n* ON (PRD §8.1, K6).

## Relay module

- **Trigger level:** not confirmed yet (PRD Q2). Firmware assumes **active-LOW** (`RELAY_ACTIVE_LOW 1`).
  Check on the bench: with the ESP32 off, connect IN1 to GND — if the relay clicks ON, it is active-LOW.
  If it is active-HIGH, set `RELAY_ACTIVE_LOW 0` in `config.h`.
- Power the relay coils from the 5 V supply (JD-VCC), not from the ESP32's 3.3 V pin. Keep the
  opto-isolation jumper as the module's manual describes and share GND only where it requires.

## Safety

- Develop with **LED / low-voltage loads** only (rule 10).
- Mains wiring only in P8.3, by or with a qualified electrician: fused, enclosed, relay contacts rated
  for the fans' start current.

## To do on the bench (P0.2)

- [ ] Confirm the relay trigger level and update this file.
- [ ] Add photos of the wired board.
- [ ] If pins run short, move the 8 switches to a PCF8574 I²C expander and note it here.
