#include <unity.h>

#include <cstring>
#include <limits>

#include "control/ControlParamsMerger.h"
#include "control/ControlParamsSerializer.h"
#include "observability/DebugCommandParser.h"

void setUp() {}
void tearDown() {}

namespace
{
// Independent regression oracle for the original wire order and mask mapping.
constexpr float ControlParams::*kMembers[] = {
    &ControlParams::kpBalance,
    &ControlParams::kdBalance,
    &ControlParams::kpSpeed,
    &ControlParams::kiSpeed,
    &ControlParams::maxSpeedIntegralTorque,
    &ControlParams::kpYaw,
    &ControlParams::kdYaw,
    &ControlParams::wheelRadius,
    &ControlParams::maxTorque
};

constexpr ControlParams kRequested{
    1.0f, -2.0f, 3.0f, -4.0f, 5.0f, 6.0f, -7.0f, 0.125f, 9.0f
};

constexpr char kExpectedRecord[] =
    "PARAMS kpBalance=1.000000 kdBalance=-2.000000 kpSpeed=3.000000 "
    "kiSpeed=-4.000000 maxSpeedIntegralTorque=5.000000 kpYaw=6.000000 "
    "kdYaw=-7.000000 wheelRadius=0.125000 maxTorque=9.000000\n";

ParsedDebugCommand parse(const char* line)
{
    DebugCommandParser parser;
    ParsedDebugCommand result{};
    while (*line)
        result = parser.push(*line++);
    return result;
}

void assertSameParams(const ControlParams& expected, const ControlParams& actual)
{
    for (auto member : kMembers)
        TEST_ASSERT_EQUAL_FLOAT(expected.*member, actual.*member);
}
}

void test_parse_merge_serialize_all_parameters()
{
    const auto parsed = parse(
        "SET_PARAMS maxTorque=9 wheelRadius=0.125 kdYaw=-7 kpYaw=6 "
        "maxSpeedIntegralTorque=5 kiSpeed=-4 kpSpeed=3 kdBalance=-2 kpBalance=1\n");

    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(parsed.status));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::SET_PARAMS),
        static_cast<int>(parsed.type));
    TEST_ASSERT_EQUAL_HEX16(0x01FF, parsed.paramsMask);
    assertSameParams(kRequested, parsed.params);

    ControlParams updated{};
    TEST_ASSERT_TRUE(mergeControlParams(defaultControlParams(),
        parsed.params, parsed.paramsMask, updated));
    assertSameParams(kRequested, updated);

    char buffer[256]{};
    const auto length = serializeControlParams(updated, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL(sizeof(kExpectedRecord) - 1, length);
    TEST_ASSERT_EQUAL_STRING(kExpectedRecord, buffer);
}

void test_each_mask_updates_only_its_original_field()
{
    const auto current = defaultControlParams();
    for (std::size_t i = 0; i < sizeof(kMembers) / sizeof(kMembers[0]); ++i)
    {
        const auto mask = static_cast<uint16_t>(1u << i);
        ControlParams updated{};
        TEST_ASSERT_TRUE(mergeControlParams(current, kRequested, mask, updated));
        auto expected = current;
        expected.*kMembers[i] = kRequested.*kMembers[i];
        assertSameParams(expected, updated);
    }
}

void test_non_finite_values_and_error_precedence()
{
    const float nonFinite[] = {
        std::numeric_limits<float>::quiet_NaN(),
        std::numeric_limits<float>::infinity(),
        -std::numeric_limits<float>::infinity()
    };

    for (auto member : kMembers)
    {
        for (float value : nonFinite)
        {
            auto params = defaultControlParams();
            params.*member = value;
            TEST_ASSERT_EQUAL_INT(static_cast<int>(ControlParamsValidationError::NON_FINITE),
                static_cast<int>(validateControlParams(params)));
        }
    }

    auto params = defaultControlParams();
    params.wheelRadius = 0.0f;
    params.maxTorque = std::numeric_limits<float>::quiet_NaN();
    TEST_ASSERT_EQUAL_INT(static_cast<int>(ControlParamsValidationError::NON_FINITE),
        static_cast<int>(validateControlParams(params)));
}

void test_invalid_update_is_atomic_and_range_check_is_not_in_parser()
{
    const auto current = defaultControlParams();
    const auto parsed = parse("SET_PARAMS kpBalance=12 wheelRadius=0\n");
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(parsed.status));
    TEST_ASSERT_EQUAL_HEX16(0x0081, parsed.paramsMask);

    auto updated = kRequested;
    TEST_ASSERT_FALSE(mergeControlParams(current, parsed.params, parsed.paramsMask, updated));
    assertSameParams(kRequested, updated);

    TEST_ASSERT_FALSE(mergeControlParams(current, kRequested, 0x8001, updated));
    assertSameParams(kRequested, updated);

    // Non-selected request fields are ignored, even when individually invalid.
    auto partial = kRequested;
    partial.maxTorque = std::numeric_limits<float>::quiet_NaN();
    TEST_ASSERT_TRUE(mergeControlParams(current, partial, 1, updated));
    auto expected = current;
    expected.kpBalance = partial.kpBalance;
    assertSameParams(expected, updated);
}

void test_serializer_exact_capacity_and_truncation()
{
    char buffer[sizeof(kExpectedRecord)]{};
    const std::size_t needed = sizeof(kExpectedRecord);

    TEST_ASSERT_EQUAL(needed - 1, serializeControlParams(kRequested, buffer, needed));
    TEST_ASSERT_EQUAL_STRING(kExpectedRecord, buffer);

    for (std::size_t capacity = 1; capacity < needed; ++capacity)
    {
        std::memset(buffer, 'X', sizeof(buffer));
        TEST_ASSERT_EQUAL(0, serializeControlParams(kRequested, buffer, capacity));
        TEST_ASSERT_EQUAL('\0', buffer[0]);
        TEST_ASSERT_EQUAL('X', buffer[capacity]);
    }

    buffer[0] = 'X';
    TEST_ASSERT_EQUAL(0, serializeControlParams(kRequested, buffer, 0));
    TEST_ASSERT_EQUAL('X', buffer[0]);
    TEST_ASSERT_EQUAL(0, serializeControlParams(kRequested, nullptr, needed));
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_parse_merge_serialize_all_parameters);
    RUN_TEST(test_each_mask_updates_only_its_original_field);
    RUN_TEST(test_non_finite_values_and_error_precedence);
    RUN_TEST(test_invalid_update_is_atomic_and_range_check_is_not_in_parser);
    RUN_TEST(test_serializer_exact_capacity_and_truncation);
    return UNITY_END();
}
