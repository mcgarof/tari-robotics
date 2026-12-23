#include <unity.h>
#include <cstring>

#include "observability/FlightRecorderStatus.h"

void setUp() {}
void tearDown() {}

namespace
{
struct Sample
{
    uint32_t timestampUs;
};
}

void test_empty_recorders_are_armed()
{
    FlightRecorder<Sample, 3> fast;
    FlightRecorder<Sample, 2> slow;

    const auto status = captureFlightRecorderStatus(fast, slow, MotionTestFlightCapture{});
    TEST_ASSERT_FALSE(status.fast.frozen);
    TEST_ASSERT_EQUAL_UINT32(0, status.fast.sampleCount);
    TEST_ASSERT_EQUAL_UINT32(3, status.fast.capacity);
    TEST_ASSERT_FALSE(status.slow.frozen);
    TEST_ASSERT_EQUAL_UINT32(0, status.slow.sampleCount);
    TEST_ASSERT_EQUAL_UINT32(2, status.slow.capacity);
}

void test_counts_saturate_at_capacity_and_snapshot_is_independent()
{
    FlightRecorder<Sample, 3> fast;
    FlightRecorder<Sample, 2> slow;
    for (uint32_t i = 0; i < 5; ++i)
        fast.record(i, Sample{});
    slow.record(1, Sample{});
    fast.freeze();
    fast.record(99, Sample{});

    const auto status = captureFlightRecorderStatus(fast, slow, MotionTestFlightCapture{});
    TEST_ASSERT_TRUE(status.fast.frozen);
    TEST_ASSERT_EQUAL_UINT32(3, status.fast.sampleCount);
    TEST_ASSERT_FALSE(status.slow.frozen);
    TEST_ASSERT_EQUAL_UINT32(1, status.slow.sampleCount);

    slow.record(2, Sample{});
    const auto next = captureFlightRecorderStatus(fast, slow, MotionTestFlightCapture{});
    TEST_ASSERT_EQUAL_UINT32(2, next.slow.sampleCount);
    TEST_ASSERT_EQUAL_UINT32(1, status.slow.sampleCount);
    Sample newest{};
    TEST_ASSERT_TRUE(fast.get(2, newest));
    TEST_ASSERT_EQUAL_UINT32(4, newest.timestampUs);
}

void test_clear_preserves_frozen_and_rearm_clears_it()
{
    FlightRecorder<Sample, 3> fast;
    FlightRecorder<Sample, 2> slow;
    fast.record(1, Sample{});
    slow.record(1, Sample{});
    fast.freeze();
    slow.freeze();

    fast.clear();
    const auto cleared = captureFlightRecorderStatus(fast, slow, MotionTestFlightCapture{});
    TEST_ASSERT_TRUE(cleared.fast.frozen);
    TEST_ASSERT_EQUAL_UINT32(0, cleared.fast.sampleCount);
    TEST_ASSERT_TRUE(cleared.slow.frozen);
    TEST_ASSERT_EQUAL_UINT32(1, cleared.slow.sampleCount);

    fast.rearm();
    slow.rearm();
    const auto rearmed = captureFlightRecorderStatus(fast, slow, MotionTestFlightCapture{});
    TEST_ASSERT_FALSE(rearmed.fast.frozen);
    TEST_ASSERT_FALSE(rearmed.slow.frozen);
    TEST_ASSERT_EQUAL_UINT32(0, rearmed.fast.sampleCount);
    TEST_ASSERT_EQUAL_UINT32(0, rearmed.slow.sampleCount);
}

void test_status_wire_format_and_capacity()
{
    const FlightRecorderStatus status{{true, 3200, 3200}, {false, 420, 1300}};
    const char expected[] = "R,2,1,3200,3200,0,420,1300,0,0,0,0,0,0,0,0\n";
    char buffer[256]{};
    const auto length = std::strlen(expected);
    TEST_ASSERT_EQUAL_UINT(length,
        serializeFlightRecorderStatus(status, buffer, length + 1));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
    TEST_ASSERT_EQUAL_UINT(0, serializeFlightRecorderStatus(status, buffer, length));
    TEST_ASSERT_EQUAL_UINT(0, serializeFlightRecorderStatus(status, nullptr, sizeof(buffer)));
    TEST_ASSERT_EQUAL_UINT(0, serializeFlightRecorderStatus(status, buffer, 0));
}

void test_capture_context_is_read_only_and_tied_to_frozen_buffers()
{
    FlightRecorder<Sample, 3> fast;
    FlightRecorder<Sample, 2> slow;
    MotionTestFlightCapture capture;
    TEST_ASSERT_TRUE(capture.onStartResult(MotionTestRequestResult::STARTED, true, fast, slow));
    const auto active = captureFlightRecorderStatus(fast, slow, capture);
    TEST_ASSERT_TRUE(active.capture.active);
    TEST_ASSERT_FALSE(active.capture.associated);
    TEST_ASSERT_FALSE(active.capture.excitationStarted);
    TEST_ASSERT_EQUAL_UINT32(0, active.capture.durationMs);
    TEST_ASSERT_FALSE(fast.frozen());

    fast.record(0, Sample{});
    slow.record(0, Sample{});
    // A timestamp of zero is valid, including wrap of the microsecond clock.
    const MotionTestStatus terminal{MotionTestState::COMPLETED,
        MotionTestAbortReason::NONE, true, 600, 600, 0};
    TEST_ASSERT_TRUE(capture.finishIfTerminal(terminal, fast, slow));

    const auto frozen = captureFlightRecorderStatus(fast, slow, capture);
    TEST_ASSERT_FALSE(frozen.capture.active);
    TEST_ASSERT_TRUE(frozen.capture.associated);
    TEST_ASSERT_TRUE(frozen.capture.excitationStarted);
    TEST_ASSERT_EQUAL_UINT32(0, frozen.capture.excitationStartedAtUs);
    char buffer[256]{};
    TEST_ASSERT_TRUE(serializeFlightRecorderStatus(frozen, buffer, sizeof(buffer)) != 0);
    TEST_ASSERT_EQUAL_STRING("R,2,1,1,3,1,1,2,0,1,2,0,600,600,1,0\n", buffer);

    // Repeated reads do not touch buffers or the stored observation.
    TEST_ASSERT_TRUE(captureFlightRecorderStatus(fast, slow, capture).capture.associated);
    TEST_ASSERT_EQUAL_UINT(1, fast.size());
    TEST_ASSERT_TRUE(fast.frozen());
    capture.invalidateFrozenCapture();
    fast.clear();
    slow.clear();
    const auto cleared = captureFlightRecorderStatus(fast, slow, capture);
    TEST_ASSERT_FALSE(cleared.capture.associated);
    TEST_ASSERT_FALSE(cleared.capture.excitationStarted);
    TEST_ASSERT_EQUAL_UINT32(0, cleared.capture.durationMs);
    TEST_ASSERT_TRUE(frozen.capture.associated);
}

void test_abort_before_excitation_and_defensive_buffer_check()
{
    FlightRecorder<Sample, 3> fast;
    FlightRecorder<Sample, 2> slow;
    MotionTestFlightCapture capture;
    capture.onStartResult(MotionTestRequestResult::STARTED, true, fast, slow);
    const MotionTestStatus terminal{MotionTestState::ABORTED,
        MotionTestAbortReason::OPERATOR_REQUEST, false, 10, 100, 0};
    capture.finishIfTerminal(terminal, fast, slow);
    const auto status = captureFlightRecorderStatus(fast, slow, capture);
    TEST_ASSERT_TRUE(status.capture.associated);
    TEST_ASSERT_FALSE(status.capture.excitationStarted);
    char buffer[256]{};
    TEST_ASSERT_TRUE(serializeFlightRecorderStatus(status, buffer, sizeof(buffer)) != 0);
    TEST_ASSERT_EQUAL_STRING("R,2,1,0,3,1,0,2,0,1,3,1,10,100,0,0\n", buffer);

    // A frozen association must never be reported for a live buffer.
    fast.rearm();
    TEST_ASSERT_FALSE(captureFlightRecorderStatus(fast, slow, capture).capture.associated);
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_empty_recorders_are_armed);
    RUN_TEST(test_counts_saturate_at_capacity_and_snapshot_is_independent);
    RUN_TEST(test_clear_preserves_frozen_and_rearm_clears_it);
    RUN_TEST(test_status_wire_format_and_capacity);
    RUN_TEST(test_capture_context_is_read_only_and_tied_to_frozen_buffers);
    RUN_TEST(test_abort_before_excitation_and_defensive_buffer_check);
    return UNITY_END();
}
