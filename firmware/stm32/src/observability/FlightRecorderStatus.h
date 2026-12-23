#pragma once

#include <cstdint>
#include <limits>

#include "observability/FlightRecorder.h"
#include "observability/MotionTestFlightCapture.h"
#include "observability/RecordSchema.h"

struct FlightBufferStatus
{
    bool frozen;
    uint32_t sampleCount;
    uint32_t capacity;
};

// Terminal test metadata belongs to the frozen buffers, not to the latest
// motion-test runner status. Without an association, all terminal fields
// have canonical false/zero values (IDLE/NONE).
struct FlightMotionCaptureStatus
{
    bool active = false;
    bool associated = false;
    uint8_t testState = static_cast<uint8_t>(MotionTestState::IDLE);
    uint8_t abortReason = static_cast<uint8_t>(MotionTestAbortReason::NONE);
    uint32_t elapsedMs = 0;
    uint32_t durationMs = 0;
    bool excitationStarted = false;
    uint32_t excitationStartedAtUs = 0;
};

struct FlightRecorderStatus
{
    FlightBufferStatus fast;
    FlightBufferStatus slow;
    FlightMotionCaptureStatus capture{};
};

template<typename Sample, std::size_t Capacity>
FlightBufferStatus captureFlightBufferStatus(
    const FlightRecorder<Sample, Capacity>& recorder)
{
    static_assert(Capacity <= std::numeric_limits<uint32_t>::max(),
        "Flight recorder capacity exceeds wire format");
    return {
        recorder.frozen(),
        static_cast<uint32_t>(recorder.size()),
        static_cast<uint32_t>(recorder.capacity())
    };
}

// Capture both buffers in the main-loop command dispatcher without changing
// recording state. This is a point-in-time observation, not a reservation.
template<typename FastSample, std::size_t FastCapacity,
    typename SlowSample, std::size_t SlowCapacity>
FlightRecorderStatus captureFlightRecorderStatus(
    const FlightRecorder<FastSample, FastCapacity>& fast,
    const FlightRecorder<SlowSample, SlowCapacity>& slow,
    const MotionTestFlightCapture& capture)
{
    FlightRecorderStatus status{
        captureFlightBufferStatus(fast),
        captureFlightBufferStatus(slow),
        {}
    };
    status.capture.active = capture.active();

    const auto frozen = capture.frozenStatus();
    if (!status.capture.active && status.fast.frozen && status.slow.frozen && frozen)
    {
        status.capture.associated = true;
        status.capture.testState = static_cast<uint8_t>(frozen->state);
        status.capture.abortReason = static_cast<uint8_t>(frozen->abortReason);
        status.capture.elapsedMs = frozen->elapsedMs;
        status.capture.durationMs = frozen->durationMs;
        status.capture.excitationStarted = frozen->excitationStarted;
        status.capture.excitationStartedAtUs = frozen->excitationStartedAtUs;
    }
    return status;
}

inline constexpr auto kFlightRecorderStatusSchema = record_schema::makeRecordSchema(
    "R", 2, "FlightRecorderStatus",
    record_schema::field("fast_frozen", "-", &FlightRecorderStatus::fast, &FlightBufferStatus::frozen),
    record_schema::field("fast_sample_count", "count", &FlightRecorderStatus::fast, &FlightBufferStatus::sampleCount),
    record_schema::field("fast_capacity", "count", &FlightRecorderStatus::fast, &FlightBufferStatus::capacity),
    record_schema::field("slow_frozen", "-", &FlightRecorderStatus::slow, &FlightBufferStatus::frozen),
    record_schema::field("slow_sample_count", "count", &FlightRecorderStatus::slow, &FlightBufferStatus::sampleCount),
    record_schema::field("slow_capacity", "count", &FlightRecorderStatus::slow, &FlightBufferStatus::capacity),
    record_schema::field("capture_active", "-", &FlightRecorderStatus::capture, &FlightMotionCaptureStatus::active),
    record_schema::field("capture_associated", "-", &FlightRecorderStatus::capture, &FlightMotionCaptureStatus::associated),
    record_schema::withEnumValues(
        record_schema::field("capture_test_state", "-", &FlightRecorderStatus::capture, &FlightMotionCaptureStatus::testState),
        kMotionTestStateValues),
    record_schema::withEnumValues(
        record_schema::field("capture_abort_reason", "-", &FlightRecorderStatus::capture, &FlightMotionCaptureStatus::abortReason),
        kMotionTestAbortReasonValues),
    record_schema::field("capture_elapsed_ms", "ms", &FlightRecorderStatus::capture, &FlightMotionCaptureStatus::elapsedMs),
    record_schema::field("capture_duration_ms", "ms", &FlightRecorderStatus::capture, &FlightMotionCaptureStatus::durationMs),
    record_schema::field("capture_excitation_started", "-", &FlightRecorderStatus::capture, &FlightMotionCaptureStatus::excitationStarted),
    record_schema::field("capture_excitation_started_at_us", "us", &FlightRecorderStatus::capture, &FlightMotionCaptureStatus::excitationStartedAtUs));

static_assert(record_schema::validSchema(kFlightRecorderStatusSchema),
    "Invalid flight recorder status schema");

inline std::size_t serializeFlightRecorderStatus(
    const FlightRecorderStatus& status, char* buffer, std::size_t capacity)
{
    return record_schema::serializeRecord(
        kFlightRecorderStatusSchema, status, buffer, capacity);
}
