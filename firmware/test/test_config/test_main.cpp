// pio test -e native -f test_config   (P13: USB settings commands)
#include <config_cmd.h>
#include <string.h>
#include <unity.h>

using namespace protocol;

void setUp() {}
void tearDown() {}

void test_info_and_reboot() {
  ConfigCommand c;
  TEST_ASSERT_TRUE(parseConfigCommand("{\"cmd\":\"info\"}", &c));
  TEST_ASSERT_EQUAL(ConfigCommand::INFO, c.kind);
  TEST_ASSERT_TRUE(parseConfigCommand("{\"cmd\":\"reboot\"}", &c));
  TEST_ASSERT_EQUAL(ConfigCommand::REBOOT, c.kind);
}

void test_set_all_fields() {
  ConfigCommand c;
  TEST_ASSERT_TRUE(parseConfigCommand(
      "{\"cmd\":\"set\",\"url\":\"https://abc.supabase.co\",\"key\":\"abcdefghijklmnopqrstuvwxyz12\","
      "\"ssid\":\"Vishal's iphone\",\"pass\":\"12345678\",\"ap_pass\":\"setup-pass\"}",
      &c));
  TEST_ASSERT_EQUAL(ConfigCommand::SET, c.kind);
  TEST_ASSERT_TRUE(c.has_url && c.has_key && c.has_wifi && c.has_ap);
  TEST_ASSERT_EQUAL_STRING("https://abc.supabase.co", c.url);
  TEST_ASSERT_EQUAL_STRING("Vishal's iphone", c.ssid);
  TEST_ASSERT_EQUAL_STRING("12345678", c.pass);
}

void test_set_wifi_only_open_network() {
  ConfigCommand c;
  TEST_ASSERT_TRUE(parseConfigCommand("{\"cmd\":\"set\",\"ssid\":\"Cafe\"}", &c));
  TEST_ASSERT_TRUE(c.has_wifi && !c.has_url && !c.has_key);
  TEST_ASSERT_EQUAL_STRING("", c.pass);
}

void test_rejects_bad_input() {
  ConfigCommand c;
  TEST_ASSERT_FALSE(parseConfigCommand("hello", &c));
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"erase\"}", &c));
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"set\"}", &c));                                  // nothing
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"set\",\"url\":\"http://x.supabase.co\"}", &c));  // not https
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"set\",\"key\":\"short\"}", &c));
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"set\",\"ssid\":\"x\",\"pass\":\"1234\"}", &c));  // WPA2 < 8
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"set\",\"pass\":\"12345678\"}", &c));            // no ssid
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"set\",\"ssid\":\"123456789012345678901234567890123\"}", &c));
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"set\",\"ap_pass\":\"short\"}", &c));
  TEST_ASSERT_FALSE(parseConfigCommand("{\"cmd\":\"set\",\"ssid\":\"x\",\"evil\":1}", &c));
  TEST_ASSERT_EQUAL(ConfigCommand::INVALID, c.kind);
  TEST_ASSERT_TRUE(strlen(c.error) > 0);
}

void test_info_answer_never_contains_the_key() {
  DeviceInfo d = {"1.1.0", "AA:BB", "Home", true, "10.0.0.5", -50, "https://x.supabase.co", true, 200, "zc-123456"};
  char out[512];
  size_t n = buildInfo(d, out, sizeof(out));
  TEST_ASSERT_TRUE(n > 0);
  TEST_ASSERT_EQUAL_INT(0, strncmp(out, "ZC> {", 5));
  TEST_ASSERT_NOT_NULL(strstr(out, "\"key_set\":true"));
  TEST_ASSERT_NULL(strstr(out, "\"key\":"));
  TEST_ASSERT_EQUAL(0, buildInfo(d, out, 20));
}

void test_result_lines() {
  char out[128];
  buildResult(true, "", out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("ZC> {\"ok\":true}", out);
  buildResult(false, "nothing to set", out, sizeof(out));
  TEST_ASSERT_EQUAL_STRING("ZC> {\"ok\":false,\"error\":\"nothing to set\"}", out);
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_info_and_reboot);
  RUN_TEST(test_set_all_fields);
  RUN_TEST(test_set_wifi_only_open_network);
  RUN_TEST(test_rejects_bad_input);
  RUN_TEST(test_info_answer_never_contains_the_key);
  RUN_TEST(test_result_lines);
  return UNITY_END();
}
