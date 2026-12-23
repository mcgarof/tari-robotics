#include <unity.h>
#include "observability/MotionTestCommandResult.h"
#include "observability/DebugTransaction.h"

void setUp() {}
void tearDown() {}

namespace
{
using Result = MotionTestRequestResult;
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};
constexpr MotionStepConfig kStep{{0.25f, 0.1f}, 20, 100, 50};
}

void test_disabled_and_unauthorized()
{
    MotionTestStartHandoff handoff(10);
    MotionCommandArbiter disabled(kLimits, 200, 0);
    TEST_ASSERT_TRUE(handoff.submit(kStep, 0, disabled, true) == Result::NOT_AVAILABLE);
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    TEST_ASSERT_TRUE(handoff.submit(kStep, 0, arbiter, true) == Result::NOT_AUTHORIZED);
    arbiter.setSelection(MotionSourceSelection::NORMAL, 0);
    TEST_ASSERT_TRUE(handoff.submit(kStep, 0, arbiter, true) == Result::NOT_AUTHORIZED);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    TEST_ASSERT_TRUE(handoff.submit(kStep, 0, arbiter, false) == Result::NOT_AUTHORIZED);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 1, true) == Result::NO_REQUEST);
}

void test_one_pending_request_starts_in_control_cycle()
{
    MotionTestStartHandoff handoff(10);
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    TEST_ASSERT_TRUE(handoff.submit(kStep, 100, arbiter, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(arbiter.testStatus().state == MotionTestState::IDLE);
    const MotionStepConfig second{{0.5f, 0.2f}, 0, 50, 10};
    TEST_ASSERT_TRUE(handoff.submit(second, 101, arbiter, true) == Result::BUSY);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 107, true) == Result::STARTED);
    TEST_ASSERT_TRUE(arbiter.update(126, 126000u, true).owner == MotionCommandOwner::LOCAL_TEST);
    TEST_ASSERT_EQUAL_FLOAT(0.0f, arbiter.update(126, 126000u, true).command.velocity);
    TEST_ASSERT_EQUAL_FLOAT(0.25f, arbiter.update(127, 127000u, true).command.velocity);
    TEST_ASSERT_EQUAL_FLOAT(0.1f, arbiter.update(127, 127000u, true).command.steering);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 127, true) == Result::NO_REQUEST);
    TEST_ASSERT_TRUE(handoff.submit(second, 128, arbiter, true) == Result::BUSY);
    arbiter.abortTest(129);
    TEST_ASSERT_TRUE(arbiter.testStatus().state == MotionTestState::ABORTED);
    TEST_ASSERT_TRUE(arbiter.update(130, 130000u, true).owner == MotionCommandOwner::NONE);
    arbiter.abortTest(131);
    TEST_ASSERT_TRUE(arbiter.testStatus().abortReason == MotionTestAbortReason::OPERATOR_REQUEST);
    TEST_ASSERT_EQUAL_UINT32(22, arbiter.testStatus().elapsedMs);
}

void test_current_safety_and_selection_are_rechecked()
{
    MotionTestStartHandoff handoff(10);
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    TEST_ASSERT_TRUE(handoff.submit(kStep, 10, arbiter, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 11, false) == Result::NOT_AUTHORIZED);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 12, true) == Result::NO_REQUEST);
    TEST_ASSERT_TRUE(handoff.submit(kStep, 13, arbiter, true) == Result::QUEUED);
    arbiter.setSelection(MotionSourceSelection::UNAVAILABLE, 14);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 14, true) == Result::NOT_AUTHORIZED);
    arbiter.setSelection(MotionSourceSelection::TEST, 50);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 50, true) == Result::NO_REQUEST);
    TEST_ASSERT_TRUE(arbiter.testStatus().state == MotionTestState::IDLE);
}

void test_expiry_and_millisecond_rollover()
{
    MotionTestStartHandoff handoff(10);
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    TEST_ASSERT_TRUE(handoff.submit(kStep, 100, arbiter, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 111, true) == Result::EXPIRED);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 112, true) == Result::NO_REQUEST);
    TEST_ASSERT_TRUE(handoff.submit(kStep, UINT32_MAX - 5u, arbiter, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 4, true) == Result::STARTED);
    TEST_ASSERT_EQUAL_UINT32(0, arbiter.testStatus().elapsedMs);
}

void test_invalid_profile_and_result_mapping()
{
    MotionTestStartHandoff handoff(10);
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    const MotionStepConfig invalid[] = {
        {{2.0f, 0.1f}, 20, 100, 50},
        {{0.25f, 0.1f}, 20, 0, 50},
        {{0.25f, 0.1f}, UINT32_MAX, 100, 50},
        {{0.25f, 0.1f}, 200, 400, 50}
    };
    for (const auto& profile : invalid)
    {
        TEST_ASSERT_TRUE(handoff.submit(profile, 0, arbiter, true) == Result::QUEUED);
        TEST_ASSERT_TRUE(handoff.consume(arbiter, 1, true) == Result::INVALID_PROFILE);
        TEST_ASSERT_TRUE(arbiter.testStatus().state == MotionTestState::IDLE);
    }
    TEST_ASSERT_TRUE(motionTestStartError(Result::STARTED) == DebugError::NONE);
    TEST_ASSERT_TRUE(motionTestStartError(Result::BUSY) == DebugError::INVALID_STATE);
    TEST_ASSERT_TRUE(motionTestStartError(Result::NOT_AUTHORIZED) == DebugError::INVALID_STATE);
    TEST_ASSERT_TRUE(motionTestStartError(Result::EXPIRED) == DebugError::INVALID_STATE);
    TEST_ASSERT_TRUE(motionTestStartError(Result::INVALID_PROFILE) == DebugError::INVALID_VALUE);
    TEST_ASSERT_TRUE(motionTestStartError(Result::NOT_AVAILABLE) == DebugError::NOT_AVAILABLE);
    TEST_ASSERT_TRUE(motionTestStartError(Result::QUEUED) == DebugError::INTERNAL_ERROR);
}

void test_transaction_remains_executing_until_admission()
{
    MotionTestStartHandoff handoff(10);
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    DebugTransaction transaction;
    TEST_ASSERT_TRUE(transaction.start(DebugCommand::START_MOTION_TEST));
    TEST_ASSERT_TRUE(handoff.submit(kStep, 100, arbiter, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(transaction.state() == DebugTransaction::State::EXECUTING);
    const auto result = handoff.consume(arbiter, 101, true);
    TEST_ASSERT_TRUE(result == Result::STARTED);
    transaction.finish(motionTestStartError(result), 0);
    TEST_ASSERT_TRUE(transaction.state() == DebugTransaction::State::TERMINAL_PENDING);
}

void test_capture_intent_belongs_only_to_pending_request()
{
    MotionTestStartHandoff handoff(10);
    MotionCommandArbiter arbiter(kLimits, 200, 500);
    arbiter.setSelection(MotionSourceSelection::TEST, 0);
    TEST_ASSERT_FALSE(handoff.pendingCaptureRequested());
    TEST_ASSERT_TRUE(handoff.submit(kStep, 0, arbiter, true, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(handoff.pendingCaptureRequested());
    TEST_ASSERT_TRUE(handoff.submit(kStep, 1, arbiter, true, false) == Result::BUSY);
    TEST_ASSERT_TRUE(handoff.pendingCaptureRequested());
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 11, true) == Result::EXPIRED);
    TEST_ASSERT_FALSE(handoff.pendingCaptureRequested());

    TEST_ASSERT_TRUE(handoff.submit(kStep, 12, arbiter, true) == Result::QUEUED);
    TEST_ASSERT_FALSE(handoff.pendingCaptureRequested());
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 12, true) == Result::STARTED);
    TEST_ASSERT_FALSE(handoff.pendingCaptureRequested());
    arbiter.abortTest(13);

    TEST_ASSERT_TRUE(handoff.submit(kStep, 14, arbiter, true, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(handoff.pendingCaptureRequested());
    TEST_ASSERT_TRUE(handoff.consume(arbiter, 14, false) == Result::NOT_AUTHORIZED);
    TEST_ASSERT_FALSE(handoff.pendingCaptureRequested());
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_disabled_and_unauthorized);
    RUN_TEST(test_one_pending_request_starts_in_control_cycle);
    RUN_TEST(test_current_safety_and_selection_are_rechecked);
    RUN_TEST(test_expiry_and_millisecond_rollover);
    RUN_TEST(test_invalid_profile_and_result_mapping);
    RUN_TEST(test_transaction_remains_executing_until_admission);
    RUN_TEST(test_capture_intent_belongs_only_to_pending_request);
    return UNITY_END();
}
