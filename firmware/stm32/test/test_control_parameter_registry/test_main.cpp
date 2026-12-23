#include <unity.h>

#include "control/ControlParameterRegistry.h"
#include "control/ControlParamsValidator.h"

void setUp() {}
void tearDown() {}

void test_registry_preserves_parameter_identity()
{
    struct Expected
    {
        const char* name;
        float ControlParams::*member;
        const char* unit;
    };
    const Expected expected[] = {
        {"kpBalance", &ControlParams::kpBalance, "Nm/rad"},
        {"kdBalance", &ControlParams::kdBalance, "Nm/(rad/s)"},
        {"kpSpeed", &ControlParams::kpSpeed, "Nm/(m/s)"},
        {"kiSpeed", &ControlParams::kiSpeed, "Nm/m"},
        {"maxSpeedIntegralTorque", &ControlParams::maxSpeedIntegralTorque, "Nm"},
        {"kpYaw", &ControlParams::kpYaw, "Nm/rad"},
        {"kdYaw", &ControlParams::kdYaw, "Nm/(rad/s)"},
        {"wheelRadius", &ControlParams::wheelRadius, "m"},
        {"maxTorque", &ControlParams::maxTorque, "Nm"}
    };
    TEST_ASSERT_EQUAL(9, kControlParameterCount);
    TEST_ASSERT_EQUAL_HEX16(0x01FF, controlParameterMask());
    for (std::size_t i = 0; i < 9; ++i)
    {
        const auto* descriptor = findControlParameter(expected[i].name);
        TEST_ASSERT_NOT_NULL(descriptor);
        TEST_ASSERT_TRUE(descriptor->member == expected[i].member);
        TEST_ASSERT_EQUAL_HEX16(1u << i, descriptor->mask);
        TEST_ASSERT_EQUAL_STRING(expected[i].unit, descriptor->unit);
        TEST_ASSERT_TRUE(descriptor == &controlParameterRegistry()[i]);
    }
}

void test_unknown_parameter_names()
{
    TEST_ASSERT_NULL(findControlParameter(nullptr));
    TEST_ASSERT_NULL(findControlParameter(""));
    TEST_ASSERT_NULL(findControlParameter("unknown"));
    TEST_ASSERT_NULL(findControlParameter("KpBalance"));
}

void test_boot_defaults()
{
    constexpr auto params = defaultControlParams();
    static_assert(params.wheelRadius == 0.08255f, "Boot wheel radius");
    static_assert(params.maxTorque == 5.0f, "Boot torque limit");
    TEST_ASSERT_EQUAL_FLOAT(0.0f, params.kpBalance);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, params.kdBalance);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, params.kpSpeed);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, params.kiSpeed);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, params.maxSpeedIntegralTorque);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, params.kpYaw);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, params.kdYaw);
    TEST_ASSERT_EQUAL_FLOAT(0.08255f, params.wheelRadius);
    TEST_ASSERT_EQUAL_FLOAT(5.0f, params.maxTorque);
    TEST_ASSERT_EQUAL(static_cast<int>(ControlParamsValidationError::NONE),
        static_cast<int>(validateControlParams(params)));
}

void test_bounds_match_existing_validator()
{
    using Kind = ControlParameterBoundKind;
    for (const auto& descriptor : controlParameterRegistry())
    {
        TEST_ASSERT_EQUAL(static_cast<int>(Kind::NONE),
            static_cast<int>(descriptor.maximum.kind));
        auto params = defaultControlParams();
        params.*(descriptor.member) = 0.0f;
        const auto zero = validateControlParams(params);
        params.*(descriptor.member) = -1.0f;
        const auto negative = validateControlParams(params);

        if (descriptor.member == &ControlParams::wheelRadius ||
            descriptor.member == &ControlParams::maxTorque)
        {
            TEST_ASSERT_EQUAL(static_cast<int>(Kind::EXCLUSIVE),
                static_cast<int>(descriptor.minimum.kind));
            TEST_ASSERT_EQUAL_FLOAT(0.0f, descriptor.minimum.value);
            TEST_ASSERT_EQUAL(static_cast<int>(ControlParamsValidationError::OUT_OF_RANGE),
                static_cast<int>(zero));
            TEST_ASSERT_EQUAL(static_cast<int>(ControlParamsValidationError::OUT_OF_RANGE),
                static_cast<int>(negative));
        }
        else if (descriptor.member == &ControlParams::maxSpeedIntegralTorque)
        {
            TEST_ASSERT_EQUAL(static_cast<int>(Kind::INCLUSIVE),
                static_cast<int>(descriptor.minimum.kind));
            TEST_ASSERT_EQUAL_FLOAT(0.0f, descriptor.minimum.value);
            TEST_ASSERT_EQUAL(static_cast<int>(ControlParamsValidationError::NONE),
                static_cast<int>(zero));
            TEST_ASSERT_EQUAL(static_cast<int>(ControlParamsValidationError::OUT_OF_RANGE),
                static_cast<int>(negative));
        }
        else
        {
            TEST_ASSERT_EQUAL(static_cast<int>(Kind::NONE),
                static_cast<int>(descriptor.minimum.kind));
            TEST_ASSERT_EQUAL(static_cast<int>(ControlParamsValidationError::NONE),
                static_cast<int>(zero));
            TEST_ASSERT_EQUAL(static_cast<int>(ControlParamsValidationError::NONE),
                static_cast<int>(negative));
        }
    }
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_registry_preserves_parameter_identity);
    RUN_TEST(test_unknown_parameter_names);
    RUN_TEST(test_boot_defaults);
    RUN_TEST(test_bounds_match_existing_validator);
    return UNITY_END();
}
