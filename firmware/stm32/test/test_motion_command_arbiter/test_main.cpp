#include <unity.h>
#include <limits>

// Arduino wiring.h defines EXTERNAL as a macro. Reproduce that include
// environment in native builds to catch identifier collisions at compile time.
#ifndef EXTERNAL
#define EXTERNAL 0
#endif

#include "control/MotionCommandArbiter.h"

namespace
{
// Synthetic limits and timings for unit tests only.
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};
constexpr uint32_t kExternalTimeoutMs = 200;
constexpr uint32_t kMaxTestDurationMs = 1000;
constexpr MotionCommand kExternal{0.5f, 0.25f};
constexpr MotionStepConfig kStep{{-0.25f, 0.5f}, 100, 300, 200};

void assertResult(
    const MotionArbitrationResult& result,
    MotionCommandOwner owner,
    float velocity,
    float steering,
    bool fresh = false,
    bool timedOut = false)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(owner), static_cast<int>(result.owner));
    TEST_ASSERT_EQUAL_FLOAT(velocity, result.command.velocity);
    TEST_ASSERT_EQUAL_FLOAT(steering, result.command.steering);
    TEST_ASSERT_EQUAL_INT(fresh, result.externalCommandFresh);
    TEST_ASSERT_EQUAL_INT(timedOut, result.externalCommandTimedOut);
}

void assertNeutral(const MotionArbitrationResult& result, bool timedOut = false)
{
    assertResult(result, MotionCommandOwner::NONE, 0.0f, 0.0f, false, timedOut);
}

void assertStart(MotionTestStartResult expected, MotionTestStartResult actual)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(expected), static_cast<int>(actual));
}

void assertTestStatus(
    const MotionCommandArbiter& arbiter,
    MotionTestState state,
    MotionTestAbortReason reason = MotionTestAbortReason::NONE)
{
    const auto status = arbiter.testStatus();
    TEST_ASSERT_EQUAL_INT(static_cast<int>(state), static_cast<int>(status.state));
    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(reason), static_cast<int>(status.abortReason));
}
}

void setUp() {}
void tearDown() {}

void test_unavailable_selector_admits_neither_source()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(MotionSourceSelection::UNAVAILABLE),
                          static_cast<int>(arbiter.selection()));
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(kExternal, 0));
    assertStart(MotionTestStartResult::NOT_AUTHORIZED, arbiter.startTest(kStep, 0, true));
    assertNeutral(arbiter.update(0, 0u, true));
    assertTestStatus(arbiter, MotionTestState::IDLE);
}

void test_normal_external_freshness_and_timeout()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 10);
    assertNeutral(arbiter.update(10, 10000u, true));
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 11));
    assertResult(arbiter.update(11, 11000u, true), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
    // A stable selector reading must not reset the watchdog.
    arbiter.setSelection(MotionSourceSelection::NORMAL, 100);
    assertResult(arbiter.update(211, 211000u, true), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
    assertNeutral(arbiter.update(212, 212000u, true), true);
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 213));
    assertResult(arbiter.update(213, 213000u, true), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
}

void test_normal_robot_inactive_preserves_external_reference_contract()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 0);
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 10));
    // RobotController, not the arbiter, gates normal-mode actuator output.
    assertResult(arbiter.update(10, 10000u, false), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
    assertStart(MotionTestStartResult::NOT_AUTHORIZED, arbiter.startTest(kStep, 10, true));
}

void test_rejected_external_reference_does_not_refresh_watchdog()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 0);
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 10));
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand({1.01f, 0.0f}, 100));
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(
        {0.0f, std::numeric_limits<float>::quiet_NaN()}, 150));
    assertResult(arbiter.update(210, 210000u, true), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
    assertNeutral(arbiter.update(211, 211000u, true), true);
}

void test_expired_reference_cannot_reappear_after_clock_wrap()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 10);
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 10));
    assertNeutral(arbiter.update(211, 211000u, true), true);
    // Simulate later observations across a whole counter wrap.
    assertNeutral(arbiter.update(std::numeric_limits<uint32_t>::max(), (std::numeric_limits<uint32_t>::max()) * 1000u, true), true);
    assertNeutral(arbiter.update(10, 10000u, true), true);
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 11));
    assertResult(arbiter.update(11, 11000u, true), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
}

void test_external_freshness_through_normal_clock_rollover()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    const uint32_t start = std::numeric_limits<uint32_t>::max() - 99;
    arbiter.setSelection(MotionSourceSelection::NORMAL, start);
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, start));
    assertResult(arbiter.update(100, 100000u, true), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
    assertNeutral(arbiter.update(101, 101000u, true), true);
}

void test_selector_transition_revokes_external_reference()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 0);
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 10));
    assertResult(arbiter.update(10, 10000u, true), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
    arbiter.setSelection(MotionSourceSelection::TEST, 20);
    assertNeutral(arbiter.update(20, 20000u, true));
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(kExternal, 21));
    arbiter.setSelection(MotionSourceSelection::NORMAL, 22);
    assertNeutral(arbiter.update(22, 22000u, true));
    TEST_ASSERT_TRUE(arbiter.acceptExternalCommand(kExternal, 23));
    assertResult(arbiter.update(23, 23000u, true), MotionCommandOwner::EXTERNAL_COMMAND, 0.5f, 0.25f, true);
}

void test_test_selection_requires_explicit_start_and_active_robot()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    assertNeutral(arbiter.update(1, 1000u, true));
    assertStart(MotionTestStartResult::NOT_AUTHORIZED, arbiter.startTest(kStep, 2, false));
    assertNeutral(arbiter.update(3, 3000u, true));
    assertStart(MotionTestStartResult::STARTED, arbiter.startTest(kStep, 4, true));
    assertResult(arbiter.update(4, 4000u, true), MotionCommandOwner::LOCAL_TEST, 0.0f, 0.0f);
    assertResult(arbiter.update(104, 104000u, true), MotionCommandOwner::LOCAL_TEST, -0.25f, 0.5f);
}

void test_test_exclusive_ownership_and_completion()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    assertStart(MotionTestStartResult::STARTED, arbiter.startTest(kStep, 0, true));
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(kExternal, 200));
    assertStart(MotionTestStartResult::BUSY, arbiter.startTest(kStep, 200, true));
    arbiter.setSelection(MotionSourceSelection::TEST, 250);
    assertResult(arbiter.update(300, 300000u, true), MotionCommandOwner::LOCAL_TEST, -0.25f, 0.5f);
    assertResult(arbiter.update(400, 400000u, true), MotionCommandOwner::LOCAL_TEST, 0.0f, 0.0f);
    assertNeutral(arbiter.update(600, 600000u, true));
    assertTestStatus(arbiter, MotionTestState::COMPLETED);
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(kExternal, 601));
    assertNeutral(arbiter.update(601, 601000u, true));
    arbiter.setSelection(MotionSourceSelection::NORMAL, 602);
    assertNeutral(arbiter.update(602, 602000u, true));
}

void test_robot_not_active_aborts_test_without_restart()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    assertStart(MotionTestStartResult::STARTED, arbiter.startTest(kStep, 0, true));
    assertResult(arbiter.update(100, 100000u, true), MotionCommandOwner::LOCAL_TEST, -0.25f, 0.5f);
    assertNeutral(arbiter.update(101, 101000u, false));
    assertTestStatus(arbiter, MotionTestState::ABORTED,
                     MotionTestAbortReason::PERMISSION_LOST);
    assertNeutral(arbiter.update(102, 102000u, true));
}

void test_mode_transition_aborts_test_even_without_intermediate_update()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    assertStart(MotionTestStartResult::STARTED, arbiter.startTest(kStep, 0, true));
    assertResult(arbiter.update(100, 100000u, true), MotionCommandOwner::LOCAL_TEST, -0.25f, 0.5f);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 101);
    assertTestStatus(arbiter, MotionTestState::ABORTED,
                     MotionTestAbortReason::PERMISSION_LOST);
    arbiter.setSelection(MotionSourceSelection::TEST, 102);
    assertNeutral(arbiter.update(103, 103000u, true));
}

void test_manual_abort_and_unavailable_selector()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    assertStart(MotionTestStartResult::STARTED, arbiter.startTest(kStep, 0, true));
    arbiter.abortTest(120);
    assertTestStatus(arbiter, MotionTestState::ABORTED,
                     MotionTestAbortReason::OPERATOR_REQUEST);
    assertNeutral(arbiter.update(120, 120000u, true));
    assertStart(MotionTestStartResult::STARTED, arbiter.startTest(kStep, 150, true));
    arbiter.setSelection(MotionSourceSelection::UNAVAILABLE, 260);
    assertNeutral(arbiter.update(260, 260000u, true));
    assertTestStatus(arbiter, MotionTestState::ABORTED,
                     MotionTestAbortReason::PERMISSION_LOST);
    TEST_ASSERT_FALSE(arbiter.acceptExternalCommand(kExternal, 261));
}

void test_excitation_marker_uses_cycle_timestamp_and_survives_revocation()
{
    MotionCommandArbiter arbiter(kLimits, kExternalTimeoutMs, kMaxTestDurationMs);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    assertStart(MotionTestStartResult::STARTED, arbiter.startTest(kStep, 0, true));
    arbiter.update(99, 99400u, true);
    TEST_ASSERT_FALSE(arbiter.testStatus().excitationStarted);
    arbiter.update(101, 101723u, true);
    TEST_ASSERT_TRUE(arbiter.testStatus().excitationStarted);
    TEST_ASSERT_EQUAL_UINT32(101723u, arbiter.testStatus().excitationStartedAtUs);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 102);
    assertTestStatus(arbiter, MotionTestState::ABORTED, MotionTestAbortReason::PERMISSION_LOST);
    TEST_ASSERT_TRUE(arbiter.testStatus().excitationStarted);
    TEST_ASSERT_EQUAL_UINT32(101723u, arbiter.testStatus().excitationStartedAtUs);

    arbiter.setSelection(MotionSourceSelection::TEST, 103);
    assertStart(MotionTestStartResult::STARTED, arbiter.startTest(kStep, 103, true));
    // Nominal excitation boundary passed, but selector revoked before update.
    arbiter.setSelection(MotionSourceSelection::NORMAL, 203);
    assertTestStatus(arbiter, MotionTestState::ABORTED, MotionTestAbortReason::PERMISSION_LOST);
    TEST_ASSERT_FALSE(arbiter.testStatus().excitationStarted);
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_unavailable_selector_admits_neither_source);
    RUN_TEST(test_normal_external_freshness_and_timeout);
    RUN_TEST(test_normal_robot_inactive_preserves_external_reference_contract);
    RUN_TEST(test_rejected_external_reference_does_not_refresh_watchdog);
    RUN_TEST(test_expired_reference_cannot_reappear_after_clock_wrap);
    RUN_TEST(test_external_freshness_through_normal_clock_rollover);
    RUN_TEST(test_selector_transition_revokes_external_reference);
    RUN_TEST(test_test_selection_requires_explicit_start_and_active_robot);
    RUN_TEST(test_test_exclusive_ownership_and_completion);
    RUN_TEST(test_robot_not_active_aborts_test_without_restart);
    RUN_TEST(test_mode_transition_aborts_test_even_without_intermediate_update);
    RUN_TEST(test_manual_abort_and_unavailable_selector);
    RUN_TEST(test_excitation_marker_uses_cycle_timestamp_and_survives_revocation);
    return UNITY_END();
}
