// Copy to include/secrets.h (gitignored) and fill in. Never commit secrets.h.
#pragma once

// Optional fallback. Normally set Wi-Fi on the setup page instead (P4.7): it is saved
// in the ESP32 and survives re-flashing. Leave as is to use only the setup page.
#define WIFI_SSID "your-wifi-name"
#define WIFI_PASSWORD "your-wifi-password"

// Password of the ESP32's own setup network "ZoneControl-Setup" (8-63 characters).
// Anyone with it can change the Wi-Fi, so pick a real one and keep it with the team.
#define SETUP_AP_PASSWORD "change-me-to-8-or-more-chars"

// Project URL only — NOT the service-role key and NOT the anon key.
#define SUPABASE_URL "https://<project-ref>.supabase.co"

// From: python scripts/gen_device_key.py esp32
#define ESP32_DEVICE_KEY "paste-the-esp32-device-key-here"
