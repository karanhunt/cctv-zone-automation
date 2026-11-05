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
  return UNITY_END();
}
