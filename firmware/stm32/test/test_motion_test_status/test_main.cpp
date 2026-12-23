#include <unity.h>
#include <cstring>
#include "observability/MotionTestStatusRecord.h"

namespace
{
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};
constexpr MotionStepConfig kStep{{0.25f, 0.0f}, 0, 100, 50};
}

void setUp() {}
void tearDown() {}

void test_disabled_normal_status_and_bounds()
{
    MotionCommandArbiter arbiter(kLimits, 200, 0);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 0);
    const auto status = captureMotionTestStatus(arbiter, MotionCommandOwner::NONE);
    char buffer[256]{};
    const char expected[] = "M,1,1,0,0,0,0,0,0\n";
    const auto length = std::strlen(expected);
    TEST_ASSERT_EQUAL_UINT(length, serializeMotionTestStatus(status, buffer, length + 1));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
    TEST_ASSERT_EQUAL_UINT(0, serializeMotionTestStatus(status, buffer, length));
    TEST_ASSERT_EQUAL_UINT(0, serializeMotionTestStatus(status, nullptr, sizeof(buffer)));
    TEST_ASSERT_EQUAL_UINT(0, serializeMotionTestStatus(status, buffer, 0));
}

void test_running_then_aborted_status()
{
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestStartResult::STARTED),
        static_cast<int>(arbiter.startTest(kStep, 0, true)));
    const auto run = arbiter.update(20, 20000u, true);
    const auto running = captureMotionTestStatus(arbiter, run.owner);
    char buffer[256]{};
    TEST_ASSERT_TRUE(serializeMotionTestStatus(running, buffer, sizeof(buffer)) != 0);
    TEST_ASSERT_EQUAL_STRING("M,1,2,2,1,0,20,150,500\n", buffer);

    arbiter.abortTest(25);
    const auto next = arbiter.update(25, 25000u, true);
    const auto aborted = captureMotionTestStatus(arbiter, next.owner);
    TEST_ASSERT_TRUE(serializeMotionTestStatus(aborted, buffer, sizeof(buffer)) != 0);
    TEST_ASSERT_EQUAL_STRING("M,1,2,0,3,1,25,150,500\n", buffer);

    // The earlier status is an owned snapshot, not a live view.
    TEST_ASSERT_TRUE(serializeMotionTestStatus(running, buffer, sizeof(buffer)) != 0);
    TEST_ASSERT_EQUAL_STRING("M,1,2,2,1,0,20,150,500\n", buffer);
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_disabled_normal_status_and_bounds);
    RUN_TEST(test_running_then_aborted_status);
    return UNITY_END();
}
