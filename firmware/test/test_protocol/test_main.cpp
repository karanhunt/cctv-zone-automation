// pio test -e native -f test_protocol
#include <math.h>
#include <protocol.h>
#include <string.h>
#include <unity.h>

using namespace protocol;

void setUp() {}
void tearDown() {}

static Report sample() {
  Report r = {};
  r.firmware = "1.0.0";
  r.temperature_c = 29.5f;
  r.co2_ppm = 850;
  r.ldr = 420;
  r.manual[0] = false;
  r.actual[0] = true;
  r.actual[4] = true;
  r.rssi = -61;
  return r;
}

void test_request_matches_PRD_example() {
  char buf[512];
  size_t n = buildRequest(sample(), buf, sizeof(buf));
  TEST_ASSERT_GREATER_THAN(0, n);
  TEST_ASSERT_EQUAL_STRING(
      "{\"firmware\":\"1.0.0\",\"temperature_c\":29.5,\"co2_ppm\":850,\"ldr\":420,"
      "\"manual\":[false,false,false,false,false,false,false,false],"
      "\"actual\":[true,false,false,false,true,false,false,false],\"rssi\":-61}",
      buf);
}

void test_failed_sensors_are_null() {
  Report r = sample();
  r.temperature_c = NAN;
  r.co2_ppm = -1;
  r.ldr = -1;
  char buf[512];
  buildRequest(r, buf, sizeof(buf));
  TEST_ASSERT_NOT_NULL(strstr(buf, "\"temperature_c\":null"));
  TEST_ASSERT_NOT_NULL(strstr(buf, "\"co2_ppm\":null"));
  TEST_ASSERT_NOT_NULL(strstr(buf, "\"ldr\":null"));
}

void test_request_too_small_buffer_returns_zero() {
  char buf[32];
  TEST_ASSERT_EQUAL(0, buildRequest(sample(), buf, sizeof(buf)));
}

void test_parse_valid_response() {
  const char* body = "{\"automation_enabled\":true,\"target\":[true,false,false,false,true,false,false,false]}";
  bool t[8] = {};
  bool a = false;
  TEST_ASSERT_TRUE(parseResponse(body, strlen(body), t, &a));
  TEST_ASSERT_TRUE(a);
  TEST_ASSERT_TRUE(t[0]);
  TEST_ASSERT_TRUE(t[4]);
  TEST_ASSERT_FALSE(t[1]);
}

void test_bad_responses_keep_last_target() {
  const char* bad[] = {
      "",
      "not json",
      "{\"error\":{\"code\":\"INVALID_DEVICE_KEY\",\"message\":\"x\"}}",
      "{\"automation_enabled\":true,\"target\":[true,false]}",
      "{\"automation_enabled\":true,\"target\":[1,0,0,0,0,0,0,0]}",
      "{\"target\":[true,false,false,false,true,false,false,false]}",
  };
  for (const char* b : bad) {
    bool t[8] = {true, true, true, true, true, true, true, true};
    bool a = true;
    TEST_ASSERT_FALSE_MESSAGE(parseResponse(b, strlen(b), t, &a), b);
    for (int i = 0; i < 8; i++) TEST_ASSERT_TRUE(t[i]);  // untouched
  }
}

int main() {
  UNITY_BEGIN();
  RUN_TEST(test_request_matches_PRD_example);
  RUN_TEST(test_failed_sensors_are_null);
  RUN_TEST(test_request_too_small_buffer_returns_zero);
  RUN_TEST(test_parse_valid_response);
  RUN_TEST(test_bad_responses_keep_last_target);
  return UNITY_END();
}
