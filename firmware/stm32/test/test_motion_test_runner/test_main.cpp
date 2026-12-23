#include <unity.h>
#include <limits>

#include "control/MotionTestRunner.h"

namespace
{
// Synthetic values exercise the lifecycle, not physical motor limits.
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};
constexpr uint32_t kMaxDurationMs = 1000;
constexpr MotionStepConfig kConfig{{0.25f, -0.5f}, 100, 300, 200};

void assertCommand(const MotionCommand& command, float velocity, float steering)
{
    TEST_ASSERT_EQUAL_FLOAT(velocity, command.velocity);
    TEST_ASSERT_EQUAL_FLOAT(steering, command.steering);
}

void assertNeutral(const MotionCommand& command)
{
    assertCommand(command, 0.0f, 0.0f);
}

void assertStatus(
    const MotionTestRunner& runner,
    MotionTestState state,
    MotionTestAbortReason reason,
    uint32_t elapsedMs,
    uint32_t durationMs)
{
    const auto status = runner.status();
    TEST_ASSERT_EQUAL_INT(static_cast<int>(state), static_cast<int>(status.state));
    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(reason), static_cast<int>(status.abortReason));
    TEST_ASSERT_EQUAL_UINT32(elapsedMs, status.elapsedMs);
    TEST_ASSERT_EQUAL_UINT32(durationMs, status.durationMs);
}

void assertStartResult(
    MotionTestStartResult expected,
    MotionTestStartResult actual)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(expected), static_cast<int>(actual));
}
}

void setUp() {}
void tearDown() {}

void test_initially_idle_and_neutral()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStatus(runner, MotionTestState::IDLE, MotionTestAbortReason::NONE, 0, 0);
    assertNeutral(runner.update(100, 100000u, true));
    runner.abort(200);
    assertStatus(runner, MotionTestState::IDLE, MotionTestAbortReason::NONE, 0, 0);
}

void test_explicit_authorized_start_is_required()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::NOT_AUTHORIZED,
                      runner.start(kConfig, 10, false));
    assertNeutral(runner.update(200, 200000u, true));
    assertStatus(runner, MotionTestState::IDLE, MotionTestAbortReason::NONE, 0, 0);
    assertStartResult(MotionTestStartResult::STARTED,
                      runner.start(kConfig, 300, true));
    assertStatus(runner, MotionTestState::RUNNING, MotionTestAbortReason::NONE, 0, 600);
}

void test_invalid_profile_does_not_start()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    auto config = kConfig;
    config.target.velocity = 1.1f;
    assertStartResult(MotionTestStartResult::INVALID_PROFILE,
                      runner.start(config, 0, true));
    config = kConfig;
    config.excitationMs = 701;
    assertStartResult(MotionTestStartResult::INVALID_PROFILE,
                      runner.start(config, 0, true));
    assertStatus(runner, MotionTestState::IDLE, MotionTestAbortReason::NONE, 0, 0);
}

void test_invalid_clock_interval_limit_rejected()
{
    MotionTestRunner runner(kLimits, 0x80000000U);
    assertStartResult(MotionTestStartResult::INVALID_PROFILE,
                      runner.start(kConfig, 0, true));
}

void test_normal_lifecycle_and_exact_completion()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED,
                      runner.start(kConfig, 1000, true));
    assertNeutral(runner.update(1099, 1099000u, true));
    assertCommand(runner.update(1100, 1100000u, true), 0.25f, -0.5f);
    assertCommand(runner.update(1399, 1399000u, true), 0.25f, -0.5f);
    assertNeutral(runner.update(1400, 1400000u, true));
    assertStatus(runner, MotionTestState::RUNNING, MotionTestAbortReason::NONE, 400, 600);
    assertNeutral(runner.update(1600, 1600000u, true));
    assertStatus(runner, MotionTestState::COMPLETED, MotionTestAbortReason::NONE, 600, 600);
    assertNeutral(runner.update(9999, 9999000u, true));
    assertStatus(runner, MotionTestState::COMPLETED, MotionTestAbortReason::NONE, 600, 600);
}

void test_busy_start_does_not_replace_profile_or_time_origin()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    auto config = kConfig;
    assertStartResult(MotionTestStartResult::STARTED, runner.start(config, 100, true));
    config.target = {-0.5f, 0.7f};
    assertStartResult(MotionTestStartResult::BUSY, runner.start(config, 150, true));
    assertCommand(runner.update(200, 200000u, true), 0.25f, -0.5f);
    assertStatus(runner, MotionTestState::RUNNING, MotionTestAbortReason::NONE, 100, 600);
    assertNeutral(runner.update(700, 700000u, true));
    assertStatus(runner, MotionTestState::COMPLETED, MotionTestAbortReason::NONE, 600, 600);
}

void test_permission_loss_is_terminal()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 10, true));
    assertCommand(runner.update(110, 110000u, true), 0.25f, -0.5f);
    assertNeutral(runner.update(111, 111000u, false));
    assertStatus(runner, MotionTestState::ABORTED,
                 MotionTestAbortReason::PERMISSION_LOST, 101, 600);
    assertNeutral(runner.update(112, 112000u, true));
    runner.abort(500);
    assertStatus(runner, MotionTestState::ABORTED,
                 MotionTestAbortReason::PERMISSION_LOST, 101, 600);
}

void test_permission_loss_at_completion_takes_precedence()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 0, true));
    assertNeutral(runner.update(600, 600000u, false));
    assertStatus(runner, MotionTestState::ABORTED,
                 MotionTestAbortReason::PERMISSION_LOST, 600, 600);
}

void test_manual_abort_is_terminal()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 100, true));
    assertCommand(runner.update(200, 200000u, true), 0.25f, -0.5f);
    runner.abort(201);
    assertNeutral(runner.update(300, 300000u, true));
    runner.abort(400);
    assertStatus(runner, MotionTestState::ABORTED,
                 MotionTestAbortReason::OPERATOR_REQUEST, 101, 600);
}

void test_explicit_restart_after_terminal_result()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 0, true));
    runner.abort(50);
    assertStartResult(MotionTestStartResult::NOT_AUTHORIZED,
                      runner.start(kConfig, 100, false));
    auto invalid = kConfig;
    invalid.excitationMs = 0;
    assertStartResult(MotionTestStartResult::INVALID_PROFILE,
                      runner.start(invalid, 100, true));
    assertStatus(runner, MotionTestState::ABORTED,
                 MotionTestAbortReason::OPERATOR_REQUEST, 50, 600);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 100, true));
    assertStatus(runner, MotionTestState::RUNNING, MotionTestAbortReason::NONE, 0, 600);
    assertNeutral(runner.update(700, 700000u, true));
    runner.abort(800);
    assertStatus(runner, MotionTestState::COMPLETED, MotionTestAbortReason::NONE, 600, 600);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 900, true));
    assertStatus(runner, MotionTestState::RUNNING, MotionTestAbortReason::NONE, 0, 600);
}

void test_skipped_samples_are_not_replayed()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 0, true));
    assertNeutral(runner.update(500, 500000u, true));
    assertNeutral(runner.update(5000, 5000000u, true));
    assertStatus(runner, MotionTestState::COMPLETED, MotionTestAbortReason::NONE, 600, 600);
}

void test_millis_rollover()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    const uint32_t start = std::numeric_limits<uint32_t>::max() - 49;
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, start, true));
    assertNeutral(runner.update(49, 49000u, true));
    assertCommand(runner.update(50, 50000u, true), 0.25f, -0.5f);
    assertStatus(runner, MotionTestState::RUNNING, MotionTestAbortReason::NONE, 100, 600);
    assertNeutral(runner.update(550, 550000u, true));
    assertStatus(runner, MotionTestState::COMPLETED, MotionTestAbortReason::NONE, 600, 600);
}

void test_observed_clock_discontinuity_aborts()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 1000, true));
    assertCommand(runner.update(1100, 1100000u, true), 0.25f, -0.5f);
    assertNeutral(runner.update(1099, 1099000u, true));
    assertStatus(runner, MotionTestState::ABORTED,
                 MotionTestAbortReason::CLOCK_DISCONTINUITY, 100, 600);

    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 2000, true));
    assertNeutral(runner.update(1999, 1999000u, true));
    assertStatus(runner, MotionTestState::ABORTED,
                 MotionTestAbortReason::CLOCK_DISCONTINUITY, 0, 600);
}

void assertNoExcitation(const MotionTestRunner& runner)
{
    TEST_ASSERT_FALSE(runner.status().excitationStarted);
    TEST_ASSERT_EQUAL_UINT32(0, runner.status().excitationStartedAtUs);
}

void assertExcitationAt(const MotionTestRunner& runner, uint32_t timestampUs)
{
    TEST_ASSERT_TRUE(runner.status().excitationStarted);
    TEST_ASSERT_EQUAL_UINT32(timestampUs, runner.status().excitationStartedAtUs);
}

void test_excitation_timestamp_is_first_observed_control_cycle()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertNoExcitation(runner);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 1000, true));
    assertNoExcitation(runner);
    assertNeutral(runner.update(1099, 1099456u, true));
    assertNoExcitation(runner);

    // Skip the exact nominal boundary at 1100 ms; use the actual cycle time.
    assertCommand(runner.update(1102, 1102437u, true), 0.25f, -0.5f);
    assertExcitationAt(runner, 1102437u);
    assertStartResult(MotionTestStartResult::BUSY, runner.start(kConfig, 1103, true));
    assertCommand(runner.update(1103, 1103490u, true), 0.25f, -0.5f);
    assertExcitationAt(runner, 1102437u);
    assertNeutral(runner.update(1400, 1400005u, true));
    assertExcitationAt(runner, 1102437u);
    assertNeutral(runner.update(1600, 1600005u, true));
    assertStatus(runner, MotionTestState::COMPLETED, MotionTestAbortReason::NONE, 600, 600);
    assertExcitationAt(runner, 1102437u);

    assertStartResult(MotionTestStartResult::NOT_AUTHORIZED, runner.start(kConfig, 1700, false));
    auto invalid = kConfig;
    invalid.excitationMs = 0;
    assertStartResult(MotionTestStartResult::INVALID_PROFILE, runner.start(invalid, 1700, true));
    assertExcitationAt(runner, 1102437u);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 1700, true));
    assertNoExcitation(runner);
}

void test_zero_timestamp_and_zero_reference_are_valid_excitation()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    const MotionStepConfig config{{0.0f, 0.0f}, 0, 100, 50};
    assertStartResult(MotionTestStartResult::STARTED, runner.start(config, 0, true));
    assertNoExcitation(runner);
    // Microsecond counter zero can occur at boot or rollover.
    assertNeutral(runner.update(0, 0u, true));
    assertExcitationAt(runner, 0u);
    assertNeutral(runner.update(1, 1000u, true));
    runner.abort(2);
    assertExcitationAt(runner, 0u);
}

void test_no_timestamp_if_excitation_was_never_emitted()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 0, true));
    assertNeutral(runner.update(99, 99000u, true));
    runner.abort(100);
    assertNoExcitation(runner);

    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 200, true));
    assertNeutral(runner.update(300, 300100u, false));
    assertNoExcitation(runner);

    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 400, true));
    assertNeutral(runner.update(399, 399000u, true));
    assertNoExcitation(runner);

    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 500, true));
    assertNeutral(runner.update(900, 900000u, true)); // skipped excitation
    assertNeutral(runner.update(1100, 1100000u, true));
    assertNoExcitation(runner);
}

void test_microsecond_wrap_does_not_replace_marker()
{
    MotionTestRunner runner(kLimits, kMaxDurationMs);
    assertStartResult(MotionTestStartResult::STARTED, runner.start(kConfig, 4294867u, true));
    assertCommand(runner.update(4294967u, UINT32_MAX - 99u, true), 0.25f, -0.5f);
    assertExcitationAt(runner, UINT32_MAX - 99u);
    assertCommand(runner.update(4294968u, 900u, true), 0.25f, -0.5f);
    assertExcitationAt(runner, UINT32_MAX - 99u);
    runner.revokePermission(4294969u);
    assertStatus(runner, MotionTestState::ABORTED, MotionTestAbortReason::PERMISSION_LOST, 102, 600);
    assertExcitationAt(runner, UINT32_MAX - 99u);
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_initially_idle_and_neutral);
    RUN_TEST(test_explicit_authorized_start_is_required);
    RUN_TEST(test_invalid_profile_does_not_start);
    RUN_TEST(test_invalid_clock_interval_limit_rejected);
    RUN_TEST(test_normal_lifecycle_and_exact_completion);
    RUN_TEST(test_busy_start_does_not_replace_profile_or_time_origin);
    RUN_TEST(test_permission_loss_is_terminal);
    RUN_TEST(test_permission_loss_at_completion_takes_precedence);
    RUN_TEST(test_manual_abort_is_terminal);
    RUN_TEST(test_explicit_restart_after_terminal_result);
    RUN_TEST(test_skipped_samples_are_not_replayed);
    RUN_TEST(test_millis_rollover);
    RUN_TEST(test_observed_clock_discontinuity_aborts);
    RUN_TEST(test_excitation_timestamp_is_first_observed_control_cycle);
    RUN_TEST(test_zero_timestamp_and_zero_reference_are_valid_excitation);
    RUN_TEST(test_no_timestamp_if_excitation_was_never_emitted);
    RUN_TEST(test_microsecond_wrap_does_not_replace_marker);
    return UNITY_END();
}
