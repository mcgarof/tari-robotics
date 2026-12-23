#include <unity.h>
#include <cstring>

#include "observability/FlightRecorderSerializer.h"

void setUp() {}
void tearDown() {}

void test_fast_wire_compatibility()
{
    const FastFlightSample sample{4294967295u, -32768, -32767, 32767, 0, -1, 2, -300, 400};
    char buffer[160]{};
    const char* expected = "F,1,4294967295,-32768,-32767,32767,0,-1,2,-300,400\n";
    TEST_ASSERT_EQUAL_UINT(std::strlen(expected), serializeFastFlightSample(sample, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
    TEST_ASSERT_EQUAL_UINT(0, serializeFastFlightSample(sample, buffer, std::strlen(expected)));
    TEST_ASSERT_EQUAL_STRING("", buffer);
}

void test_slow_wire_compatibility()
{
    const SlowFlightSample sample{123, -10, 20, 30, -40, 50, -60, 70, -80, -32768, 4, 255};
    char buffer[160]{};
    const char* expected = "S,1,123,-10,20,30,-40,50,-60,70,-80,-32768,4,255\n";
    TEST_ASSERT_EQUAL_UINT(std::strlen(expected), serializeSlowFlightSample(sample, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
    TEST_ASSERT_EQUAL_UINT(0, serializeSlowFlightSample(sample, nullptr, sizeof(buffer)));
}

void test_scaled_field_metadata()
{
    char buffer[160]{};
    record_schema::serializeSchemaField(kFastFlightSchema, 1, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("FIELD,1,F,1,1,pitch,INT16,mrad\n", buffer);
    record_schema::serializeSchemaEnumValue(kFastFlightSchema, 1, 0, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("ENUM_VALUE,1,F,1,1,-32768,INVALID\n", buffer);
    record_schema::serializeSchemaField(kSlowFlightSchema, 8, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("FIELD,1,S,1,8,command_steering,INT16,mrad/s\n", buffer);
    TEST_ASSERT_EQUAL_UINT(0, record_schema::schemaEnumValueCount(kSlowFlightSchema, 11));
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_fast_wire_compatibility);
    RUN_TEST(test_slow_wire_compatibility);
    RUN_TEST(test_scaled_field_metadata);
    return UNITY_END();
}
