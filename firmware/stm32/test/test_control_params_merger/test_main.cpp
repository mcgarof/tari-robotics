#include <unity.h>

#include "control/ControlParamsMerger.h"

void setUp() {}
void tearDown() {}

static ControlParams makeValidParams()
{
    return {
        10.0f,  // kpBalance
        0.5f,   // kdBalance
        1.0f,   // kpSpeed
        0.1f,   // kiSpeed
        2.0f,   // maxSpeedIntegralTorque
        1.0f,   // kpYaw
        0.2f,   // kdYaw
        0.08255f, // wheelRadius
        5.0f    // maxTorque
    };
}

void test_merge_updates_only_selected_params()
{
    const ControlParams current = makeValidParams();

    ControlParams requested{};
    requested.kpBalance = 12.5f;
    requested.kdBalance = 0.8f;

    ControlParams updated{};

    const bool ok = mergeControlParams(
        current, requested, 0x0003, updated);

    TEST_ASSERT_TRUE(ok);
    TEST_ASSERT_EQUAL_FLOAT(12.5f, updated.kpBalance);
    TEST_ASSERT_EQUAL_FLOAT(0.8f, updated.kdBalance);

    // I parametri non selezionati restano invariati.
    TEST_ASSERT_EQUAL_FLOAT(current.kpSpeed, updated.kpSpeed);
    TEST_ASSERT_EQUAL_FLOAT(current.wheelRadius, updated.wheelRadius);
    TEST_ASSERT_EQUAL_FLOAT(current.maxTorque, updated.maxTorque);
}

void test_merge_rejects_invalid_configuration()
{
    const ControlParams current = makeValidParams();

    ControlParams requested{};
    requested.wheelRadius = -0.1f;

    ControlParams updated = current;

    const bool ok = mergeControlParams(
        current, requested, (1u << 7), updated);

    TEST_ASSERT_FALSE(ok);

    // Nessuna modifica in caso di errore.
    TEST_ASSERT_EQUAL_FLOAT(current.wheelRadius, updated.wheelRadius);
}

void test_merge_rejects_invalid_mask()
{
    const ControlParams current = makeValidParams();
    ControlParams requested{};
    ControlParams updated = current;

    TEST_ASSERT_FALSE(
        mergeControlParams(current, requested, 0, updated));

    TEST_ASSERT_FALSE(
        mergeControlParams(current, requested, 0x0200, updated));
}

int main()
{
    UNITY_BEGIN();

    RUN_TEST(test_merge_updates_only_selected_params);
    RUN_TEST(test_merge_rejects_invalid_configuration);
    RUN_TEST(test_merge_rejects_invalid_mask);

    return UNITY_END();
}
