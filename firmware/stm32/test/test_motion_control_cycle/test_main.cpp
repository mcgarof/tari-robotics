#include <unity.h>
#include "control/RobotController.h"
#include "control/MotionCommandArbiter.h"

namespace
{
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};
constexpr MotionStepConfig kStep{{0.25f, 0.0f}, 0, 300, 100};
constexpr MotionCommand kExternal{0.5f, -0.25f};
constexpr float kDt = 0.001f;

ControlParams controlParams()
{
    ControlParams result{};
    result.kpBalance = 2.0f;
    result.kpSpeed = 3.0f;
    result.kpYaw = 0.1f;
    result.kdYaw = 0.2f;
    result.wheelRadius = 0.5f;
    result.maxTorque = 10.0f;
    return result;
}

SafetyStatus healthySafety()
{
    return {
        HealthState::OK,
        HealthState::OK,
        HealthState::OK,
        HealthState::OK,
        false, false, false
    };
}

void assertDisabled(const ActuatorCommand& command)
{
    TEST_ASSERT_FALSE(command.driveEnabled);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, command.leftTorque);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, command.rightTorque);
}

void assertMode(RobotMode expected, RobotMode actual)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(expected), static_cast<int>(actual));
}

struct CycleResult
{
    ActuatorCommand actuator;
    MotionArbitrationResult motion;
};

CycleResult runCycle(
    RobotController& controller,
    MotionCommandArbiter& arbiter,
    const SafetyStatus& safety,
    uint32_t nowMs)
{
    MotionArbitrationResult selected{};
    unsigned calls = 0;
    const auto actuator = controller.updateWithCommandProvider(
        RobotState{}, safety, kDt,
        [&](RobotMode mode)
        {
            ++calls;
            assertMode(controller.mode(), mode);
            selected = arbiter.update(nowMs, nowMs * 1000u, mode == RobotMode::ACTIVE);
            return selected.command;
        });
    TEST_ASSERT_EQUAL_UINT32(1, calls);
    return {actuator, selected};
}

void assertOwner(MotionCommandOwner expected, const CycleResult& result)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(expected),
                          static_cast<int>(result.motion.owner));
}

void assertTestAborted(const MotionCommandArbiter& arbiter)
{
    const auto status = arbiter.testStatus();
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestState::ABORTED),
                          static_cast<int>(status.state));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestAbortReason::PERMISSION_LOST),
                          static_cast<int>(status.abortReason));
}

void assertSameActuator(
    const ActuatorCommand& expected, const ActuatorCommand& actual)
{
    TEST_ASSERT_EQUAL_INT(expected.driveEnabled, actual.driveEnabled);
    TEST_ASSERT_EQUAL_FLOAT(expected.leftTorque, actual.leftTorque);
    TEST_ASSERT_EQUAL_FLOAT(expected.rightTorque, actual.rightTorque);
}
}

void setUp() {}
void tearDown() {}

void test_provider_is_called_once_with_current_mode_even_when_inactive()
{
    RobotController controller(controlParams());
    auto safety = healthySafety();
    unsigned calls = 0;
    RobotMode observed = RobotMode::BOOT;
    auto provider = [&](RobotMode mode)
    {
        ++calls;
        observed = mode;
        return kExternal;
    };

    assertDisabled(controller.updateWithCommandProvider(RobotState{}, safety, kDt, provider));
    TEST_ASSERT_EQUAL_UINT32(1, calls);
    assertMode(RobotMode::IDLE, observed);
    safety.enableRequested = true;
    TEST_ASSERT_TRUE(controller.updateWithCommandProvider(
        RobotState{}, safety, kDt, provider).driveEnabled);
    TEST_ASSERT_EQUAL_UINT32(2, calls);
    assertMode(RobotMode::ACTIVE, observed);
    safety.tiltExceeded = true;
    assertDisabled(controller.updateWithCommandProvider(RobotState{}, safety, kDt, provider));
    TEST_ASSERT_EQUAL_UINT32(3, calls);
    assertMode(RobotMode::SAFE_STOP, observed);
}

void test_normal_arbiter_path_matches_fixed_reference_controller()
{
    RobotController controller(controlParams());
    RobotController legacyPath(controlParams());
    MotionCommandArbiter arbiter(kLimits, 100, 0);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 0);
    auto safety = healthySafety();

    auto cycle = runCycle(controller, arbiter, safety, 0);
    assertSameActuator(legacyPath.update(RobotState{}, MotionCommand{}, safety, kDt),
                       cycle.actuator);
    safety.enableRequested = true;
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 10));
    cycle = runCycle(controller, arbiter, safety, 10);
    assertOwner(MotionCommandOwner::EXTERNAL_COMMAND, cycle);
    TEST_ASSERT_TRUE(cycle.motion.externalCommandFresh);
    assertSameActuator(legacyPath.update(RobotState{}, kExternal, safety, kDt),
                       cycle.actuator);
    cycle = runCycle(controller, arbiter, safety, 111);
    assertOwner(MotionCommandOwner::NONE, cycle);
    TEST_ASSERT_FALSE(cycle.motion.externalCommandFresh);
    TEST_ASSERT_TRUE(cycle.motion.externalCommandTimedOut);
    assertSameActuator(legacyPath.update(RobotState{}, MotionCommand{}, safety, kDt),
                       cycle.actuator);
}

void test_same_cycle_safety_revocation_aborts_test()
{
    // Exercise disable, unavailable feedback/SAFE_STOP, and motor fault.
    for (unsigned scenario = 0; scenario < 3; ++scenario)
    {
        RobotController controller(controlParams());
        MotionCommandArbiter arbiter(kLimits, 100, 500);
        arbiter.setSelection(MotionSourceSelection::TEST, 0);
        auto safety = healthySafety();
        assertDisabled(runCycle(controller, arbiter, safety, 0).actuator);
        safety.enableRequested = true;
        TEST_ASSERT_TRUE(runCycle(controller, arbiter, safety, 1).actuator.driveEnabled);
        TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestStartResult::STARTED),
            static_cast<int>(arbiter.startTest(kStep, 1, controller.mode() == RobotMode::ACTIVE)));
        auto cycle = runCycle(controller, arbiter, safety, 2);
        assertOwner(MotionCommandOwner::LOCAL_TEST, cycle);
        TEST_ASSERT_TRUE(cycle.actuator.driveEnabled);
        TEST_ASSERT_EQUAL_FLOAT(kStep.target.velocity, cycle.motion.command.velocity);

        if (scenario == 0)
            safety.enableRequested = false;
        else if (scenario == 1)
            safety.wheelFeedback = HealthState::UNAVAILABLE;
        else
            safety.motorController = HealthState::FAULT;

        cycle = runCycle(controller, arbiter, safety, 3);
        assertDisabled(cycle.actuator);
        assertOwner(MotionCommandOwner::NONE, cycle);
        assertTestAborted(arbiter);
        TEST_ASSERT_EQUAL_FLOAT(0.0f, cycle.motion.command.velocity);
        TEST_ASSERT_EQUAL_FLOAT(0.0f, cycle.motion.command.steering);
    }
}

void test_recovery_does_not_restart_aborted_test()
{
    RobotController controller(controlParams());
    MotionCommandArbiter arbiter(kLimits, 100, 500);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    auto safety = healthySafety();
    runCycle(controller, arbiter, safety, 0);
    safety.enableRequested = true;
    runCycle(controller, arbiter, safety, 1);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestStartResult::STARTED),
        static_cast<int>(arbiter.startTest(kStep, 1, true)));
    assertOwner(MotionCommandOwner::LOCAL_TEST, runCycle(controller, arbiter, safety, 2));
    safety.tiltExceeded = true;
    assertDisabled(runCycle(controller, arbiter, safety, 3).actuator);
    assertTestAborted(arbiter);
    safety.tiltExceeded = false;
    safety.enableRequested = false;
    safety.resetRequested = true;
    runCycle(controller, arbiter, safety, 4);
    safety.resetRequested = false;
    runCycle(controller, arbiter, safety, 5);
    safety.enableRequested = true;
    const auto cycle = runCycle(controller, arbiter, safety, 6);
    assertMode(RobotMode::ACTIVE, controller.mode());
    assertOwner(MotionCommandOwner::NONE, cycle);
    TEST_ASSERT_TRUE(cycle.actuator.driveEnabled);
    assertTestAborted(arbiter);
}

void test_zero_test_duration_limit_keeps_local_tests_disabled()
{
    MotionCommandArbiter arbiter(kLimits, 100, 0);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionTestStartResult::INVALID_PROFILE),
                          static_cast<int>(arbiter.startTest(kStep, 0, true)));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionCommandOwner::NONE),
                          static_cast<int>(arbiter.update(1, 1000u, true).owner));
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_provider_is_called_once_with_current_mode_even_when_inactive);
    RUN_TEST(test_normal_arbiter_path_matches_fixed_reference_controller);
    RUN_TEST(test_same_cycle_safety_revocation_aborts_test);
    RUN_TEST(test_recovery_does_not_restart_aborted_test);
    RUN_TEST(test_zero_test_duration_limit_keeps_local_tests_disabled);
    return UNITY_END();
}
