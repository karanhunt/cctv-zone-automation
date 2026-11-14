// pio test -e native -f test_core
#include <core.h>
#include <math.h>
#include <unity.h>

using namespace core;

void setUp() {}
void tearDown() {}

static const bool F8[8] = {false, false, false, false, false, false, false, false};

void test_priority_table_PRD_8_1() {
  TEST_ASSERT_TRUE(relayWant(true, false));   // wall switch ON wins
  TEST_ASSERT_TRUE(relayWant(true, true));
  TEST_ASSERT_TRUE(relayWant(false, true));   // follows target
  TEST_ASSERT_FALSE(relayWant(false, false));
}

void test_relay_bank_starts_all_off() {
  RelayBank b;
  for (int i = 0; i < 8; i++) TEST_ASSERT_FALSE(b.state()[i]);
}

void test_T17_same_target_100_times_never_rewrites() {
  RelayBank b;
  bool target[8] = {true, false, false, false, true, false, false, false};
  bool changed[8];
  TEST_ASSERT_EQUAL(2, b.apply(F8, target, changed));
  for (int k = 0; k < 100; k++) TEST_ASSERT_EQUAL(0, b.apply(F8, target, changed));
}

void test_T04_T05_wall_switch_forces_on_then_returns_to_target() {
  RelayBank b;
  bool manual[8] = {true, false, false, false, false, false, false, false};
  bool changed[8];
  TEST_ASSERT_EQUAL(1, b.apply(manual, F8, changed));  // T04: ON despite target OFF
  TEST_ASSERT_TRUE(changed[0] && b.state()[0]);
  TEST_ASSERT_EQUAL(1, b.apply(F8, F8, changed));      // T05: back to target (OFF)
  TEST_ASSERT_FALSE(b.state()[0]);
}

void test_switch_off_while_target_on_does_not_click() {
  RelayBank b;
  bool on1[8] = {true, false, false, false, false, false, false, false};
  bool changed[8];
  b.apply(on1, on1, changed);
  TEST_ASSERT_EQUAL(0, b.apply(F8, on1, changed));  // still ON via target — no write
}

void test_debounce_ignores_bounces_shorter_than_50ms() {
  Debouncer d(50);
  TEST_ASSERT_FALSE(d.update(false, 0));
  TEST_ASSERT_FALSE(d.update(true, 10));
  TEST_ASSERT_FALSE(d.update(false, 15));  // bounce
  TEST_ASSERT_FALSE(d.update(true, 20));
  TEST_ASSERT_FALSE(d.update(true, 69));   // 49 ms stable
  TEST_ASSERT_TRUE(d.update(true, 70));    // 50 ms stable → ON
  TEST_ASSERT_TRUE(d.update(false, 80));   // release starts
  TEST_ASSERT_FALSE(d.update(false, 130));
}

void test_debounce_first_reading_is_immediate() {
  Debouncer d(50);
  TEST_ASSERT_TRUE(d.update(true, 1000));  // switch already ON at boot
}

void test_debounce_survives_millis_wraparound() {
  Debouncer d(50);
  d.update(false, 0xFFFFFFF0u);
  d.update(true, 0xFFFFFFF8u);
  TEST_ASSERT_FALSE(d.update(true, 0x00000010u));  // 24 ms after wrap
  TEST_ASSERT_TRUE(d.update(true, 0x0000002Au));   // 50 ms
}

void test_offline_detection() {
  TEST_ASSERT_TRUE(isOffline(false, 0, 1000, 30000));      // never synced
  TEST_ASSERT_FALSE(isOffline(true, 1000, 30999, 30000));
  TEST_ASSERT_TRUE(isOffline(true, 1000, 31000, 30000));
  TEST_ASSERT_FALSE(isOffline(true, 0xFFFFFF00u, 100, 30000));  // wrap-safe
}

void test_ds18b20_validity() {
  TEST_ASSERT_TRUE(ds18b20Valid(27.5f));
  TEST_ASSERT_FALSE(ds18b20Valid(-127.0f));  // disconnected (T14)
  TEST_ASSERT_FALSE(ds18b20Valid(85.0f));    // power-on value
  TEST_ASSERT_FALSE(ds18b20Valid(NAN));
  TEST_ASSERT_FALSE(ds18b20Valid(200.0f));
}

void test_mhz19_command_checksum() {
  TEST_ASSERT_EQUAL_HEX8(kMhz19ReadCmd[8], mhz19Checksum(kMhz19ReadCmd));
}

void test_mhz19_parse_valid_frame() {
  uint8_t f[9] = {0xFF, 0x86, 0x02, 0x58, 0x47, 0x00, 0x00, 0x00, 0x00};  // 600 ppm
  f[8] = mhz19Checksum(f);
  int ppm = 0;
  TEST_ASSERT_TRUE(mhz19Parse(f, &ppm));
  TEST_ASSERT_EQUAL(600, ppm);
}

void test_mhz19_rejects_bad_checksum_and_header() {
  uint8_t f[9] = {0xFF, 0x86, 0x02, 0x58, 0x47, 0x00, 0x00, 0x00, 0x00};
  f[8] = mhz19Checksum(f) + 1;
  int ppm = -1;
  TEST_ASSERT_FALSE(mhz19Parse(f, &ppm));
  TEST_ASSERT_EQUAL(-1, ppm);
  uint8_t g[9] = {0xFF, 0x99, 0x02, 0x58, 0, 0, 0, 0, 0};
  g[8] = mhz19Checksum(g);
  TEST_ASSERT_FALSE(mhz19Parse(g, &ppm));
}

void test_adc_average() {
  int s[4] = {100, 200, 300, 401};
  TEST_ASSERT_EQUAL(250, averageAdc(s, 4));
  int hi[2] = {5000, 5000};
  TEST_ASSERT_EQUAL(4095, averageAdc(hi, 2));
  TEST_ASSERT_EQUAL(-1, averageAdc(s, 0));
}

// ---- Wi-Fi setup page (P4.7)

void test_wifi_ssid_and_password_rules() {
  TEST_ASSERT_TRUE(wifiSsidValid("Classroom"));
  TEST_ASSERT_FALSE(wifiSsidValid(""));
  TEST_ASSERT_TRUE(wifiSsidValid("12345678901234567890123456789012"));    // 32
  TEST_ASSERT_FALSE(wifiSsidValid("123456789012345678901234567890123"));  // 33
  TEST_ASSERT_TRUE(wifiPasswordValid(""));          // open network
  TEST_ASSERT_FALSE(wifiPasswordValid("1234567"));  // WPA2 needs 8+
  TEST_ASSERT_TRUE(wifiPasswordValid("12345678"));
  TEST_ASSERT_TRUE(wifiPasswordValid("123456789012345678901234567890123456789012345678901234567890123"));    // 63
  TEST_ASSERT_FALSE(wifiPasswordValid("1234567890123456789012345678901234567890123456789012345678901234"));  // 64
  TEST_ASSERT_FALSE(wifiPasswordValid("abc\tdefgh"));  // control character
}

void test_wifi_placeholder_ssid_counts_as_unset() {
  TEST_ASSERT_TRUE(wifiSsidIsPlaceholder("your-wifi-name"));
  TEST_ASSERT_TRUE(wifiSsidIsPlaceholder(""));
  TEST_ASSERT_FALSE(wifiSsidIsPlaceholder("your-wifi-name2"));
  TEST_ASSERT_FALSE(wifiSsidIsPlaceholder("HomeNet"));
}

void test_setup_portal_when_wanted() {
  const uint32_t AFTER = 120000;
  TEST_ASSERT_TRUE(setupPortalWanted(false, false, 0, AFTER, false));        // nothing saved
  TEST_ASSERT_FALSE(setupPortalWanted(true, false, 60000, AFTER, false));    // still trying
  TEST_ASSERT_TRUE(setupPortalWanted(true, false, 120000, AFTER, false));    // wrong password?
  TEST_ASSERT_FALSE(setupPortalWanted(true, true, 999999, AFTER, false));    // worked once: just reconnect
  TEST_ASSERT_TRUE(setupPortalWanted(true, true, 999999, AFTER, true));      // BOOT held
}

void test_hold_detector_fires_once_after_hold() {
  HoldDetector h(3000);
  TEST_ASSERT_FALSE(h.update(true, 1000));
  TEST_ASSERT_FALSE(h.update(true, 3999));
  TEST_ASSERT_TRUE(h.update(true, 4000));
  TEST_ASSERT_FALSE(h.update(true, 9000));   // only once per press
  TEST_ASSERT_FALSE(h.update(false, 9100));  // released
  TEST_ASSERT_FALSE(h.update(true, 9200));
  TEST_ASSERT_FALSE(h.update(false, 9300));  // short press does nothing
  TEST_ASSERT_FALSE(h.update(true, 0xFFFFFF00u));
  TEST_ASSERT_TRUE(h.update(true, 0xFFFFFF00u + 3000u));  // wraps past 2^32
}

void test_html_escape() {
  char out[64];
  TEST_ASSERT_TRUE(htmlEscape("<b>\"Lab\" & 'X'</b>", out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING("&lt;b&gt;&quot;Lab&quot; &amp; &#39;X&#39;&lt;/b&gt;", out);
  char small[6];
  TEST_ASSERT_FALSE(htmlEscape("a&b", small, sizeof(small)));  // "a&amp;b" does not fit
  TEST_ASSERT_EQUAL_STRING("a", small);
  TEST_ASSERT_TRUE(htmlEscape("", out, sizeof(out)));
  TEST_ASSERT_EQUAL_STRING("", out);
}

void test_wifi_reason_text() {
  TEST_ASSERT_EQUAL_STRING("", wifiReasonText(0));
  TEST_ASSERT_EQUAL_STRING("network not found (ESP32 sees only 2.4 GHz Wi-Fi)", wifiReasonText(201));
  TEST_ASSERT_EQUAL_STRING("wrong password (or WPA3-only network)", wifiReasonText(15));
  TEST_ASSERT_EQUAL_STRING("wrong password (or WPA3-only network)", wifiReasonText(202));
  TEST_ASSERT_EQUAL_STRING("could not connect", wifiReasonText(999));
}

void test_ssid_loose_equal() {
  TEST_ASSERT_TRUE(ssidLooseEqual("Vishal's iphone", "Vishal\xE2\x80\x99s iPhone"));  // curly apostrophe + case
  TEST_ASSERT_TRUE(ssidLooseEqual(" kilo ", "KILO"));
  TEST_ASSERT_TRUE(ssidLooseEqual("Lab", "Lab"));
  TEST_ASSERT_FALSE(ssidLooseEqual("kilo", "kilo2"));
  TEST_ASSERT_FALSE(ssidLooseEqual("kilo", "kil"));
  TEST_ASSERT_FALSE(ssidLooseEqual("", ""));
  TEST_ASSERT_FALSE(ssidLooseEqual("Vishals iPhone", "Vishal's iPhone"));  // a missing character still differs
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_priority_table_PRD_8_1);
  RUN_TEST(test_relay_bank_starts_all_off);
  RUN_TEST(test_T17_same_target_100_times_never_rewrites);
  RUN_TEST(test_T04_T05_wall_switch_forces_on_then_returns_to_target);
  RUN_TEST(test_switch_off_while_target_on_does_not_click);
  RUN_TEST(test_debounce_ignores_bounces_shorter_than_50ms);
  RUN_TEST(test_debounce_first_reading_is_immediate);
  RUN_TEST(test_debounce_survives_millis_wraparound);
  RUN_TEST(test_offline_detection);
  RUN_TEST(test_ds18b20_validity);
  RUN_TEST(test_mhz19_command_checksum);
  RUN_TEST(test_mhz19_parse_valid_frame);
  RUN_TEST(test_mhz19_rejects_bad_checksum_and_header);
  RUN_TEST(test_adc_average);
  RUN_TEST(test_wifi_ssid_and_password_rules);
  RUN_TEST(test_wifi_placeholder_ssid_counts_as_unset);
  RUN_TEST(test_setup_portal_when_wanted);
  RUN_TEST(test_hold_detector_fires_once_after_hold);
  RUN_TEST(test_html_escape);
  RUN_TEST(test_wifi_reason_text);
  RUN_TEST(test_ssid_loose_equal);
  return UNITY_END();
}
