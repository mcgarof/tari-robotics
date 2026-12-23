#include <unity.h>

#include "control/ControlParameterRegistry.h"
#include "control/RobotController.h"
#include "observability/RobotStatusRecord.h"

namespace
{
constexpr SafetyStatus healthy{
    HealthState::OK, HealthState::OK, HealthState::OK, HealthState::OK,
    false, false, false};

void test_before_first_cycle_health_is_unavailable()
{
    char buffer[256]{};
    serializeRobotStatus({}, 12, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("B,1,12,0,0,0,0,0,1,1,1,1,0,0,0,0,0,0\n", buffer);
}

void test_completed_boot_cycle_has_valid_health_and_wrapping_age()
{
    auto safety = healthy;
    safety.imu = HealthState::UNAVAILABLE;
    safety.motorController = HealthState::FAULT;
    safety.tiltExceeded = true;
    const auto snapshot = captureRobotStatus(UINT32_MAX - 2, RobotMode::BOOT, safety,
        false, false, false, false, MotionSourceSelection::UNAVAILABLE, false);
    char buffer[256]{};
    serializeRobotStatus(snapshot, 2, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("B,1,2,1,5,0,0,0,1,2,0,0,0,1,0,0,0,0\n", buffer);
}

void test_release_gate_and_drive_intent_follow_controller()
{
    RobotController controller(defaultControlParams());
    auto safety = healthy;
    auto step = [&]() {
        const auto drive = controller.update({}, {}, safety, 0.001f);
        return captureRobotStatus(100, controller.mode(), safety,
            controller.enableReleaseRequired(), true, false, drive.driveEnabled,
            MotionSourceSelection::TEST, false);
    };

    safety.enableRequested = true;
    const auto idle = step();
    TEST_ASSERT_EQUAL_UINT8(1, idle.robotMode);
    TEST_ASSERT_TRUE(idle.enableReleaseRequired);
    TEST_ASSERT_FALSE(idle.driveEnableRequested);
    safety.enableRequested = false;
    TEST_ASSERT_FALSE(step().enableReleaseRequired);
    safety.enableRequested = true;
    const auto active = step();
    char buffer[256]{};
    serializeRobotStatus(active, 103, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("B,1,103,1,3,2,1,0,0,0,0,0,1,0,0,1,2,0\n", buffer);

    safety.tiltExceeded = true;
    const auto stopped = step();
    TEST_ASSERT_EQUAL_UINT8(3, stopped.robotMode);
    TEST_ASSERT_TRUE(stopped.attitudeInitialized);
    TEST_ASSERT_TRUE(stopped.tiltExceeded);
    TEST_ASSERT_FALSE(stopped.driveEnableRequested);
    safety.tiltExceeded = false;
    safety.resetRequested = true;
    TEST_ASSERT_TRUE(step().enableReleaseRequired);
}

void test_fault_and_latched_invalid_torque_remain_distinct()
{
    auto safety = healthy;
    safety.wheelFeedback = HealthState::UNAVAILABLE;
    safety.control = HealthState::FAULT;
    const auto snapshot = captureRobotStatus(123, RobotMode::FAULT, safety,
        false, true, true, false, MotionSourceSelection::NORMAL, true);
    char buffer[256]{};
    serializeRobotStatus(snapshot, 124, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("B,1,124,1,1,4,0,0,0,0,1,2,1,0,1,0,1,1\n", buffer);
}

void test_maximum_age_and_buffer_bounds()
{
    const auto snapshot = captureRobotStatus(0, RobotMode::ACTIVE, healthy,
        false, true, true, true, MotionSourceSelection::NORMAL, false);
    char buffer[256]{};
    const auto length = serializeRobotStatus(snapshot, UINT32_MAX, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("B,1,4294967295,1,4294967295,2,0,0,0,0,0,0,1,0,1,1,1,0\n", buffer);
    TEST_ASSERT_EQUAL_UINT(length, serializeRobotStatus(snapshot, UINT32_MAX, buffer, length + 1));
    TEST_ASSERT_EQUAL_UINT(0, serializeRobotStatus(snapshot, UINT32_MAX, buffer, length));
    TEST_ASSERT_EQUAL_STRING("", buffer);
    TEST_ASSERT_EQUAL_UINT(0, serializeRobotStatus(snapshot, 0, nullptr, sizeof(buffer)));
}
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_before_first_cycle_health_is_unavailable);
    RUN_TEST(test_completed_boot_cycle_has_valid_health_and_wrapping_age);
    RUN_TEST(test_release_gate_and_drive_intent_follow_controller);
    RUN_TEST(test_fault_and_latched_invalid_torque_remain_distinct);
    RUN_TEST(test_maximum_age_and_buffer_bounds);
    return UNITY_END();
}
