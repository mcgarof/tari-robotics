#pragma once

#include "control/MotionCommandArbiter.h"
#include "observability/RecordSchema.h"

struct MotionTestStatusRecord
{
    uint8_t selection;
    uint8_t lastCommandOwner;
    uint8_t state;
    uint8_t abortReason;
    uint32_t elapsedMs;
    uint32_t durationMs;
    uint32_t maxDurationMs;
};

// Capture current lifecycle status and the owner from the last control cycle.
// Reading the status does not resolve a new command or advance the experiment.
inline MotionTestStatusRecord captureMotionTestStatus(
    const MotionCommandArbiter& arbiter,
    MotionCommandOwner lastOwner)
{
    const auto status = arbiter.testStatus();
    return {
        static_cast<uint8_t>(arbiter.selection()),
        static_cast<uint8_t>(lastOwner),
        static_cast<uint8_t>(status.state),
        static_cast<uint8_t>(status.abortReason),
        status.elapsedMs, status.durationMs, arbiter.maxTestDurationMs()
    };
}

inline constexpr auto kMotionTestStatusSchema = record_schema::makeRecordSchema(
    "M", 1, "MotionTestStatus",
    record_schema::withEnumValues(
        record_schema::field("selection", "-", &MotionTestStatusRecord::selection),
        kMotionSourceSelectionValues),
    record_schema::withEnumValues(
        record_schema::field("last_command_owner", "-", &MotionTestStatusRecord::lastCommandOwner),
        kMotionCommandOwnerValues),
    record_schema::withEnumValues(
        record_schema::field("state", "-", &MotionTestStatusRecord::state),
        kMotionTestStateValues),
    record_schema::withEnumValues(
        record_schema::field("abort_reason", "-", &MotionTestStatusRecord::abortReason),
        kMotionTestAbortReasonValues),
    record_schema::field("elapsed_ms", "ms", &MotionTestStatusRecord::elapsedMs),
    record_schema::field("duration_ms", "ms", &MotionTestStatusRecord::durationMs),
    record_schema::field("max_duration_ms", "ms", &MotionTestStatusRecord::maxDurationMs));

static_assert(record_schema::validSchema(kMotionTestStatusSchema),
    "Invalid motion test status schema");

inline std::size_t serializeMotionTestStatus(
    const MotionTestStatusRecord& status, char* buffer, std::size_t capacity)
{
    return record_schema::serializeRecord(
        kMotionTestStatusSchema, status, buffer, capacity);
}
