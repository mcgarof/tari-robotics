#include <unity.h>
#include "motor/OdescTelemetryScheduler.h"

class FakeCanBus : public CanBus
{
public:
    static constexpr uint32_t kMaxAttempts = 256;

    bool send(const CanFrame& frame) override
    {
        TEST_ASSERT_TRUE(attemptCount < kMaxAttempts);

        bool success = true;

        if (failuresRemaining > 0)
        {
            --failuresRemaining;
            success = false;
        }

        attempts[attemptCount++] = {
            frame,
            success
        };

        return success;
    }

    bool receive(CanFrame&) override
    {
        return false;
    }

    struct SendAttempt
    {
        CanFrame frame;
        bool success;
    };

    SendAttempt attempts[kMaxAttempts]{};

    uint32_t attemptCount = 0;
    uint32_t failuresRemaining = 0;
};

void test_initial_request_phases()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    scheduler.update(1000);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[0].frame.id);

    TEST_ASSERT_TRUE(
        canBus.attempts[0].frame.remote);

    TEST_ASSERT_EQUAL_UINT32(
        8,
        canBus.attempts[0].frame.length);

    scheduler.update(1001);
    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);

    scheduler.update(1002);
    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x14,
        canBus.attempts[1].frame.id);

    scheduler.update(1005);
    TEST_ASSERT_EQUAL_UINT32(3, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x29,
        canBus.attempts[2].frame.id);

    scheduler.update(1008);
    TEST_ASSERT_EQUAL_UINT32(4, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x17,
        canBus.attempts[3].frame.id);

    scheduler.update(1010);
    TEST_ASSERT_EQUAL_UINT32(5, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[4].frame.id);
}

void test_request_periodicity()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    for (uint32_t nowMs = 1000;
         nowMs < 2000;
         ++nowMs)
    {
        const uint32_t previousCount =
            canBus.attemptCount;

        scheduler.update(nowMs);

        // At most one send attempt per update.
        TEST_ASSERT_TRUE(
            canBus.attemptCount - previousCount <= 1u);
    }

    TEST_ASSERT_EQUAL_UINT32(
        242,
        canBus.attemptCount);

    TEST_ASSERT_EQUAL_UINT32(
        100,
        scheduler.stats(
            OdescTelemetryRequest::LEFT_ENCODER)
            .requestsQueued);

    TEST_ASSERT_EQUAL_UINT32(
        100,
        scheduler.stats(
            OdescTelemetryRequest::RIGHT_ENCODER)
            .requestsQueued);

    TEST_ASSERT_EQUAL_UINT32(
        20,
        scheduler.stats(
            OdescTelemetryRequest::LEFT_IQ)
            .requestsQueued);

    TEST_ASSERT_EQUAL_UINT32(
        20,
        scheduler.stats(
            OdescTelemetryRequest::RIGHT_IQ)
            .requestsQueued);

    TEST_ASSERT_EQUAL_UINT32(
        2,
        scheduler.stats(
            OdescTelemetryRequest::BUS_VOLTAGE)
            .requestsQueued);

    for (uint8_t i = 0;
         i < static_cast<uint8_t>(
             OdescTelemetryRequest::COUNT);
         ++i)
    {
        const auto& stats = scheduler.stats(
            static_cast<OdescTelemetryRequest>(i));

        TEST_ASSERT_EQUAL_UINT32(0, stats.sendFailures);
        TEST_ASSERT_EQUAL_UINT32(0, stats.retryAttempts);
        TEST_ASSERT_EQUAL_UINT32(0, stats.retrySuccesses);
        TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);
        TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);
    }
}

void test_skip_preserves_request_phase()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    scheduler.update(1000);

    TEST_ASSERT_EQUAL_UINT32(
        1,
        canBus.attemptCount);

    // Simulate a scheduling delay.
    scheduler.update(1035);

    TEST_ASSERT_EQUAL_UINT32(
        2,
        canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[1].frame.id);

    const auto& stats = scheduler.stats(
        OdescTelemetryRequest::LEFT_ENCODER);

    TEST_ASSERT_EQUAL_UINT32(2, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(2, stats.skippedSlots);
    TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);

    // Process other pending telemetry requests.
    for (uint32_t i = 0; i < 5; ++i)
    {
        scheduler.update(1035);
    }

    const uint32_t previousCount =
        canBus.attemptCount;

    scheduler.update(1039);

    TEST_ASSERT_EQUAL_UINT32(
        previousCount,
        canBus.attemptCount);

    // The original phase must be preserved.
    scheduler.update(1040);

    TEST_ASSERT_EQUAL_UINT32(
        previousCount + 1,
        canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[previousCount].frame.id);

    TEST_ASSERT_EQUAL_UINT32(3, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(2, stats.skippedSlots);
}

void test_encoder_retry_success()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    canBus.failuresRemaining = 1;

    // Initial send attempt fails.
    scheduler.update(1000);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[0].frame.id);

    TEST_ASSERT_FALSE(
        canBus.attempts[0].success);

    const auto& stats = scheduler.stats(
        OdescTelemetryRequest::LEFT_ENCODER);

    TEST_ASSERT_EQUAL_UINT32(0, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(1, stats.sendFailures);
    TEST_ASSERT_EQUAL_UINT32(0, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);

    // Retry must not occur in the same millisecond.
    scheduler.update(1000);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);

    // Retry succeeds after the configured delay.
    scheduler.update(1001);

    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[1].frame.id);

    TEST_ASSERT_TRUE(
        canBus.attempts[1].success);

    TEST_ASSERT_EQUAL_UINT32(1, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(1, stats.sendFailures);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retrySuccesses);
    TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);
    TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);

    // No additional retry.
    scheduler.update(1001);

    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    // Process other telemetry requests.
    for (uint32_t nowMs = 1002;
         nowMs < 1010;
         ++nowMs)
    {
        scheduler.update(nowMs);
    }

    TEST_ASSERT_EQUAL_UINT32(1, stats.requestsQueued);

    // Original encoder phase is preserved.
    scheduler.update(1010);

    TEST_ASSERT_EQUAL_UINT32(2, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);
}

void test_encoder_retry_failure()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    canBus.failuresRemaining = 2;

    // Initial send attempt fails.
    scheduler.update(1000);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);
    TEST_ASSERT_FALSE(canBus.attempts[0].success);

    // Retry also fails.
    scheduler.update(1001);

    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[1].frame.id);

    TEST_ASSERT_FALSE(canBus.attempts[1].success);

    const auto& stats = scheduler.stats(
        OdescTelemetryRequest::LEFT_ENCODER);

    TEST_ASSERT_EQUAL_UINT32(0, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(2, stats.sendFailures);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(0, stats.retrySuccesses);
    TEST_ASSERT_EQUAL_UINT32(1, stats.droppedRequests);
    TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);

    // No further retries before the next slot.
    for (uint32_t nowMs = 1002;
         nowMs < 1010;
         ++nowMs)
    {
        scheduler.update(nowMs);
    }

    TEST_ASSERT_EQUAL_UINT32(5, canBus.attemptCount);
    TEST_ASSERT_EQUAL_UINT32(0, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(2, stats.sendFailures);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(1, stats.droppedRequests);

    // The next scheduled request succeeds.
    scheduler.update(1010);

    TEST_ASSERT_EQUAL_UINT32(6, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[5].frame.id);

    TEST_ASSERT_TRUE(canBus.attempts[5].success);

    TEST_ASSERT_EQUAL_UINT32(1, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(2, stats.sendFailures);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(0, stats.retrySuccesses);
    TEST_ASSERT_EQUAL_UINT32(1, stats.droppedRequests);
    TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);
}

void test_encoder_retry_cancelled_by_new_slot()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    canBus.failuresRemaining = 1;

    // Initial send attempt fails.
    scheduler.update(1000);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);
    TEST_ASSERT_FALSE(canBus.attempts[0].success);

    const auto& stats = scheduler.stats(
        OdescTelemetryRequest::LEFT_ENCODER);

    TEST_ASSERT_EQUAL_UINT32(1, stats.sendFailures);
    TEST_ASSERT_EQUAL_UINT32(0, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);

    // A new slot becomes due before the retry.
    scheduler.update(1010);

    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[1].frame.id);

    TEST_ASSERT_TRUE(canBus.attempts[1].success);

    // The previous request must be abandoned.
    TEST_ASSERT_EQUAL_UINT32(1, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(1, stats.sendFailures);
    TEST_ASSERT_EQUAL_UINT32(0, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(0, stats.retrySuccesses);
    TEST_ASSERT_EQUAL_UINT32(1, stats.droppedRequests);
    TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);

    // Process other pending telemetry requests.
    for (uint32_t i = 0; i < 5; ++i)
    {
        scheduler.update(1010);
    }

    // Ensure the expired retry is not executed later.
    scheduler.update(1011);

    TEST_ASSERT_EQUAL_UINT32(1, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(0, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(1, stats.droppedRequests);
}

void test_diagnostic_requests_without_retry()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    // Initial left encoder request succeeds.
    scheduler.update(1000);

    // Left Iq request fails.
    canBus.failuresRemaining = 1;
    scheduler.update(1002);

    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x14,
        canBus.attempts[1].frame.id);

    TEST_ASSERT_FALSE(canBus.attempts[1].success);

    // No retry for left Iq.
    scheduler.update(1003);
    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    // Right encoder request succeeds.
    scheduler.update(1005);

    // Bus voltage request fails.
    canBus.failuresRemaining = 1;
    scheduler.update(1008);

    TEST_ASSERT_EQUAL_UINT32(4, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x17,
        canBus.attempts[3].frame.id);

    TEST_ASSERT_FALSE(canBus.attempts[3].success);

    // No retry for bus voltage.
    scheduler.update(1009);
    TEST_ASSERT_EQUAL_UINT32(4, canBus.attemptCount);

    // Process periodic encoder requests.
    for (uint32_t nowMs = 1010;
         nowMs < 1027;
         ++nowMs)
    {
        scheduler.update(nowMs);
    }

    // Right Iq request fails.
    canBus.failuresRemaining = 1;
    scheduler.update(1027);

    TEST_ASSERT_EQUAL_UINT32(9, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x34,
        canBus.attempts[8].frame.id);

    TEST_ASSERT_FALSE(canBus.attempts[8].success);

    // No retry for right Iq.
    scheduler.update(1028);
    TEST_ASSERT_EQUAL_UINT32(9, canBus.attemptCount);

    // Verify diagnostic request statistics.
    for (uint8_t i = static_cast<uint8_t>(
             OdescTelemetryRequest::LEFT_IQ);
         i < static_cast<uint8_t>(
             OdescTelemetryRequest::COUNT);
         ++i)
    {
        const auto& stats = scheduler.stats(
            static_cast<OdescTelemetryRequest>(i));

        TEST_ASSERT_EQUAL_UINT32(0, stats.requestsQueued);
        TEST_ASSERT_EQUAL_UINT32(1, stats.sendFailures);
        TEST_ASSERT_EQUAL_UINT32(0, stats.retryAttempts);
        TEST_ASSERT_EQUAL_UINT32(0, stats.retrySuccesses);
        TEST_ASSERT_EQUAL_UINT32(1, stats.droppedRequests);
        TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);
    }
}

void test_request_priority()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    canBus.failuresRemaining = 1;

    // Initial left encoder request fails.
    scheduler.update(1000);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);
    TEST_ASSERT_FALSE(canBus.attempts[0].success);

    // New right encoder slot takes priority.
    scheduler.update(1005);

    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x29,
        canBus.attempts[1].frame.id);

    TEST_ASSERT_TRUE(canBus.attempts[1].success);

    const auto& leftStats = scheduler.stats(
        OdescTelemetryRequest::LEFT_ENCODER);

    TEST_ASSERT_EQUAL_UINT32(0, leftStats.retryAttempts);

    // Pending encoder retry takes priority over Iq.
    scheduler.update(1005);

    TEST_ASSERT_EQUAL_UINT32(3, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[2].frame.id);

    TEST_ASSERT_TRUE(canBus.attempts[2].success);

    TEST_ASSERT_EQUAL_UINT32(1, leftStats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(1, leftStats.retrySuccesses);

    // Diagnostic request is processed last.
    scheduler.update(1005);

    TEST_ASSERT_EQUAL_UINT32(4, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x14,
        canBus.attempts[3].frame.id);

    TEST_ASSERT_TRUE(canBus.attempts[3].success);

    // No more requests are due.
    scheduler.update(1005);

    TEST_ASSERT_EQUAL_UINT32(4, canBus.attemptCount);
}

void test_scheduler_handles_uint32_wraparound()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    scheduler.update(0xFFFFFFFCu);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[0].frame.id);

    scheduler.update(0xFFFFFFFDu);
    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);

    scheduler.update(0xFFFFFFFEu);

    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x14,
        canBus.attempts[1].frame.id);

    scheduler.update(0xFFFFFFFFu);
    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    // Timer wraps around.
    scheduler.update(0x00000000u);
    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    scheduler.update(0x00000001u);

    TEST_ASSERT_EQUAL_UINT32(3, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x29,
        canBus.attempts[2].frame.id);

    scheduler.update(0x00000004u);

    TEST_ASSERT_EQUAL_UINT32(4, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x17,
        canBus.attempts[3].frame.id);

    scheduler.update(0x00000006u);

    TEST_ASSERT_EQUAL_UINT32(5, canBus.attemptCount);
    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[4].frame.id);

    // Wraparound must not generate skipped slots.
    for (uint8_t i = 0;
         i < static_cast<uint8_t>(
             OdescTelemetryRequest::COUNT);
         ++i)
    {
        const auto& stats = scheduler.stats(
            static_cast<OdescTelemetryRequest>(i));

        TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);
        TEST_ASSERT_EQUAL_UINT32(0, stats.sendFailures);
        TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);
    }
}

void test_encoder_retry_handles_uint32_wraparound()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    canBus.failuresRemaining = 1;

    // Initial send attempt fails before wraparound.
    scheduler.update(0xFFFFFFFFu);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[0].frame.id);

    TEST_ASSERT_FALSE(canBus.attempts[0].success);

    // No retry within the same millisecond.
    scheduler.update(0xFFFFFFFFu);

    TEST_ASSERT_EQUAL_UINT32(1, canBus.attemptCount);

    // Retry succeeds after wraparound.
    scheduler.update(0x00000000u);

    TEST_ASSERT_EQUAL_UINT32(2, canBus.attemptCount);

    TEST_ASSERT_EQUAL_HEX32(
        0x09,
        canBus.attempts[1].frame.id);

    TEST_ASSERT_TRUE(canBus.attempts[1].success);

    const auto& stats = scheduler.stats(
        OdescTelemetryRequest::LEFT_ENCODER);

    TEST_ASSERT_EQUAL_UINT32(1, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(1, stats.sendFailures);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retrySuccesses);
    TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);
    TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);

    // Process other telemetry requests.
    for (uint32_t nowMs = 1; nowMs < 9; ++nowMs)
    {
        scheduler.update(nowMs);
    }

    TEST_ASSERT_EQUAL_UINT32(1, stats.requestsQueued);

    // Original encoder phase is preserved.
    scheduler.update(0x00000009u);

    TEST_ASSERT_EQUAL_UINT32(2, stats.requestsQueued);
    TEST_ASSERT_EQUAL_UINT32(1, stats.retryAttempts);
    TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);
}

void test_stats_rejects_invalid_request()
{
    FakeCanBus canBus;

    OdescTelemetryScheduler scheduler(
        canBus,
        0,
        1);

    // Generate non-zero statistics for a valid request.
    scheduler.update(1000);

    TEST_ASSERT_EQUAL_UINT32(
        1,
        scheduler.stats(
            OdescTelemetryRequest::LEFT_ENCODER)
            .requestsQueued);

    const OdescTelemetryRequest invalidRequests[] = {
        OdescTelemetryRequest::COUNT,
        static_cast<OdescTelemetryRequest>(255)
    };

    for (const auto request : invalidRequests)
    {
        const auto& stats = scheduler.stats(request);

        TEST_ASSERT_EQUAL_UINT32(0, stats.requestsQueued);
        TEST_ASSERT_EQUAL_UINT32(0, stats.sendFailures);
        TEST_ASSERT_EQUAL_UINT32(0, stats.retryAttempts);
        TEST_ASSERT_EQUAL_UINT32(0, stats.retrySuccesses);
        TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);
        TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);
    }

    // Valid statistics must remain unchanged.
    TEST_ASSERT_EQUAL_UINT32(
        1,
        scheduler.stats(
            OdescTelemetryRequest::LEFT_ENCODER)
            .requestsQueued);
}

void setUp()
{
}

void tearDown()
{
}

int main()
{
    UNITY_BEGIN();

    RUN_TEST(test_initial_request_phases);
    RUN_TEST(test_request_periodicity);
    RUN_TEST(test_skip_preserves_request_phase);
    RUN_TEST(test_encoder_retry_success);
    RUN_TEST(test_encoder_retry_failure);
    RUN_TEST(test_encoder_retry_cancelled_by_new_slot);
    RUN_TEST(test_diagnostic_requests_without_retry);
    RUN_TEST(test_request_priority);
    RUN_TEST(test_scheduler_handles_uint32_wraparound);
    RUN_TEST(test_encoder_retry_handles_uint32_wraparound);
    RUN_TEST(test_stats_rejects_invalid_request);

    return UNITY_END();
}
