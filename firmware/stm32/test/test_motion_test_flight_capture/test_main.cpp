#include <unity.h>

#include "observability/FlightRecorder.h"
#include "observability/MotionTestFlightCapture.h"

void setUp() {}
void tearDown() {}

namespace
{
struct Sample { uint32_t timestampUs; int value; };
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};
constexpr MotionStepConfig kStep{{0.25f, 0.1f}, 2, 4, 2};
using Result = MotionTestRequestResult;

struct Fixture
{
    MotionCommandArbiter arbiter{kLimits, 200, 100};
    MotionTestStartHandoff handoff{10};
    MotionTestFlightCapture capture;
    FlightRecorder<Sample, 3> fast;
    FlightRecorder<Sample, 2> slow;

    Fixture()
    {
        arbiter.setSelection(MotionSourceSelection::TEST, 0);
        fast.record(10, {0, 1});
        slow.record(10, {0, 2});
        fast.freeze();
        slow.freeze();
    }

    Result consume(uint32_t nowMs, bool authorized = true)
    {
        const bool requested = handoff.pendingCaptureRequested();
        const auto result = handoff.consume(arbiter, nowMs, authorized);
        capture.onStartResult(result, requested, fast, slow);
        return result;
    }

    void start(uint32_t nowMs)
    {
        TEST_ASSERT_TRUE(handoff.submit(kStep, nowMs, arbiter, true, true) == Result::QUEUED);
        TEST_ASSERT_TRUE(consume(nowMs) == Result::STARTED);
    }

    void tick(uint32_t nowMs, uint32_t nowUs, bool authorized = true)
    {
        arbiter.update(nowMs, nowUs, authorized);
        fast.record(nowUs, {0, 3});
        slow.record(nowUs, {0, 4});
        capture.finishIfTerminal(arbiter.testStatus(), fast, slow);
    }

    void assertOldData() const
    {
        TEST_ASSERT_TRUE(fast.frozen());
        TEST_ASSERT_TRUE(slow.frozen());
        TEST_ASSERT_EQUAL_UINT(1, fast.size());
        TEST_ASSERT_EQUAL_UINT(1, slow.size());
        Sample sample{};
        TEST_ASSERT_TRUE(fast.get(0, sample));
        TEST_ASSERT_EQUAL_UINT32(10, sample.timestampUs);
        TEST_ASSERT_EQUAL_INT(1, sample.value);
        TEST_ASSERT_TRUE(slow.get(0, sample));
        TEST_ASSERT_EQUAL_INT(2, sample.value);
    }
};
}

void test_rearm_only_after_successful_opt_in_admission()
{
    Fixture f;
    TEST_ASSERT_TRUE(f.handoff.submit(kStep, 100, f.arbiter, true, true) == Result::QUEUED);
    f.assertOldData();
    TEST_ASSERT_TRUE(f.consume(111) == Result::EXPIRED);
    f.assertOldData();
    TEST_ASSERT_FALSE(f.capture.active());

    TEST_ASSERT_TRUE(f.handoff.submit(kStep, 112, f.arbiter, true, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(f.consume(113, false) == Result::NOT_AUTHORIZED);
    f.assertOldData();
    auto invalid = kStep;
    invalid.excitationMs = 0;
    TEST_ASSERT_TRUE(f.handoff.submit(invalid, 114, f.arbiter, true, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(f.consume(114) == Result::INVALID_PROFILE);
    f.assertOldData();

    TEST_ASSERT_TRUE(f.handoff.submit(kStep, 120, f.arbiter, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(f.consume(120) == Result::STARTED);
    TEST_ASSERT_FALSE(f.capture.active());
    f.assertOldData();
    f.arbiter.abortTest(121);
    TEST_ASSERT_FALSE(f.capture.finishIfTerminal(f.arbiter.testStatus(), f.fast, f.slow));
    f.assertOldData();

    f.start(130);
    TEST_ASSERT_TRUE(f.capture.active());
    TEST_ASSERT_FALSE(f.fast.frozen());
    TEST_ASSERT_FALSE(f.slow.frozen());
    TEST_ASSERT_EQUAL_UINT(0, f.fast.size());
    TEST_ASSERT_EQUAL_UINT(0, f.slow.size());
}

void test_completion_includes_terminal_cycle_and_retains_context()
{
    Fixture f;
    f.start(100);
    f.tick(100, 100123u);
    TEST_ASSERT_FALSE(f.fast.frozen());
    f.tick(102, 102123u);
    TEST_ASSERT_TRUE(f.capture.active());
    TEST_ASSERT_FALSE(f.capture.frozenStatus().has_value());
    f.tick(106, 106123u);
    f.tick(108, 108123u); // terminal cycle
    TEST_ASSERT_FALSE(f.capture.active());
    TEST_ASSERT_TRUE(f.fast.frozen());
    TEST_ASSERT_TRUE(f.slow.frozen());
    TEST_ASSERT_EQUAL_UINT(3, f.fast.size()); // ring capacity, not full test
    TEST_ASSERT_EQUAL_UINT(2, f.slow.size());
    Sample sample{};
    TEST_ASSERT_TRUE(f.fast.get(2, sample));
    TEST_ASSERT_EQUAL_UINT32(108123u, sample.timestampUs);
    TEST_ASSERT_TRUE(f.slow.get(1, sample));
    TEST_ASSERT_EQUAL_UINT32(108123u, sample.timestampUs);
    const auto status = f.capture.frozenStatus();
    TEST_ASSERT_TRUE(status.has_value());
    TEST_ASSERT_TRUE(status->state == MotionTestState::COMPLETED);
    TEST_ASSERT_TRUE(status->excitationStarted);
    TEST_ASSERT_EQUAL_UINT32(102123u, status->excitationStartedAtUs);

    // Repeated terminal observations must not mutate frozen samples or context.
    f.tick(109, 109123u);
    TEST_ASSERT_TRUE(f.fast.get(2, sample));
    TEST_ASSERT_EQUAL_UINT32(108123u, sample.timestampUs);

    TEST_ASSERT_TRUE(f.handoff.submit(kStep, 110, f.arbiter, true) == Result::QUEUED);
    TEST_ASSERT_TRUE(f.consume(110) == Result::STARTED);
    f.arbiter.abortTest(111);
    TEST_ASSERT_FALSE(f.capture.finishIfTerminal(f.arbiter.testStatus(), f.fast, f.slow));
    TEST_ASSERT_TRUE(f.capture.frozenStatus()->state == MotionTestState::COMPLETED);
    TEST_ASSERT_EQUAL_UINT32(102123u, f.capture.frozenStatus()->excitationStartedAtUs);

    f.capture.invalidateFrozenCapture();
    f.fast.rearm();
    f.slow.rearm();
    TEST_ASSERT_FALSE(f.capture.frozenStatus().has_value());
    TEST_ASSERT_FALSE(f.capture.finishIfTerminal(f.arbiter.testStatus(), f.fast, f.slow));
    TEST_ASSERT_FALSE(f.fast.frozen());
}

void test_abort_between_cycles_and_new_capture()
{
    Fixture f;
    f.start(100);
    f.tick(100, 100123u);
    f.arbiter.abortTest(101);
    TEST_ASSERT_TRUE(f.capture.finishIfTerminal(f.arbiter.testStatus(), f.fast, f.slow));
    TEST_ASSERT_TRUE(f.fast.frozen());
    TEST_ASSERT_TRUE(f.slow.frozen());
    TEST_ASSERT_EQUAL_UINT(1, f.fast.size());
    TEST_ASSERT_TRUE(f.capture.frozenStatus()->state == MotionTestState::ABORTED);
    TEST_ASSERT_FALSE(f.capture.frozenStatus()->excitationStarted);
    TEST_ASSERT_FALSE(f.capture.finishIfTerminal(f.arbiter.testStatus(), f.fast, f.slow));
    f.start(102);
    TEST_ASSERT_TRUE(f.capture.active());
    TEST_ASSERT_FALSE(f.capture.frozenStatus().has_value());
    TEST_ASSERT_EQUAL_UINT(0, f.fast.size());
}

void test_permission_loss_preserves_already_frozen_buffer()
{
    Fixture f;
    f.start(100);
    f.tick(102, 102123u);
    f.fast.freeze(); // diagnostic freeze can take precedence
    f.tick(103, 103123u, false);
    TEST_ASSERT_TRUE(f.fast.frozen());
    TEST_ASSERT_TRUE(f.slow.frozen());
    TEST_ASSERT_EQUAL_UINT(1, f.fast.size());
    TEST_ASSERT_EQUAL_UINT(2, f.slow.size());
    const auto status = f.capture.frozenStatus();
    TEST_ASSERT_TRUE(status.has_value());
    TEST_ASSERT_TRUE(status->state == MotionTestState::ABORTED);
    TEST_ASSERT_TRUE(status->abortReason == MotionTestAbortReason::PERMISSION_LOST);
    TEST_ASSERT_EQUAL_UINT32(102123u, status->excitationStartedAtUs);
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_rearm_only_after_successful_opt_in_admission);
    RUN_TEST(test_completion_includes_terminal_cycle_and_retains_context);
    RUN_TEST(test_abort_between_cycles_and_new_capture);
    RUN_TEST(test_permission_loss_preserves_already_frozen_buffer);
    return UNITY_END();
}
