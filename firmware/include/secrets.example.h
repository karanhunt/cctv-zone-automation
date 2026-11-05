// Copy to include/secrets.h (gitignored) and fill in. Never commit secrets.h.
#pragma once

#define WIFI_SSID "your-wifi-name"
#define WIFI_PASSWORD "your-wifi-password"

// Project URL only — NOT the service-role key and NOT the anon key.
#define SUPABASE_URL "https://<project-ref>.supabase.co"

// From: python scripts/gen_device_key.py esp32
#define ESP32_DEVICE_KEY "paste-the-esp32-device-key-here"
