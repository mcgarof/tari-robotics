#pragma once

#include "MotionStepProfile.h"
#include <cstdint>
#include "common/EnumValue.h"

// Keep numeric wire codes and symbolic names in one list.
#define TARI_MOTION_TEST_STATE_VALUES(X) \
    X(IDLE, 0) \
    X(RUNNING, 1) \
    X(COMPLETED, 2) \
    X(ABORTED, 3)

#define TARI_MOTION_TEST_STATE_ENUM(name, value) name = value,
enum class MotionTestState : uint8_t
{
    TARI_MOTION_TEST_STATE_VALUES(TARI_MOTION_TEST_STATE_ENUM)
};
#undef TARI_MOTION_TEST_STATE_ENUM

#define TARI_MOTION_TEST_STATE_METADATA(name, value) \
    {static_cast<uint8_t>(MotionTestState::name), #name},
inline constexpr EnumValue<uint8_t> kMotionTestStateValues[] = {
    TARI_MOTION_TEST_STATE_VALUES(TARI_MOTION_TEST_STATE_METADATA)
};
#undef TARI_MOTION_TEST_STATE_METADATA
#undef TARI_MOTION_TEST_STATE_VALUES

enum class MotionTestStartResult : uint8_t
{
    STARTED,
    BUSY,
    NOT_AUTHORIZED,
    INVALID_PROFILE
};

// Keep numeric wire codes and symbolic names in one list.
#define TARI_MOTION_TEST_ABORT_REASON_VALUES(X) \
    X(NONE, 0) \
    X(OPERATOR_REQUEST, 1) \
    X(PERMISSION_LOST, 2) \
    X(CLOCK_DISCONTINUITY, 3)

#define TARI_MOTION_TEST_ABORT_REASON_ENUM(name, value) name = value,
enum class MotionTestAbortReason : uint8_t
{
    TARI_MOTION_TEST_ABORT_REASON_VALUES(TARI_MOTION_TEST_ABORT_REASON_ENUM)
};
#undef TARI_MOTION_TEST_ABORT_REASON_ENUM

#define TARI_MOTION_TEST_ABORT_REASON_METADATA(name, value) \
    {static_cast<uint8_t>(MotionTestAbortReason::name), #name},
inline constexpr EnumValue<uint8_t> kMotionTestAbortReasonValues[] = {
    TARI_MOTION_TEST_ABORT_REASON_VALUES(TARI_MOTION_TEST_ABORT_REASON_METADATA)
};
#undef TARI_MOTION_TEST_ABORT_REASON_METADATA
#undef TARI_MOTION_TEST_ABORT_REASON_VALUES

struct MotionTestStatus
{
    MotionTestState state;
    MotionTestAbortReason abortReason;
    bool excitationStarted;
    uint32_t elapsedMs;
    uint32_t durationMs;
    // Control-cycle timestamp, in the same modulo-2^32 microsecond
    // clock domain as the flight samples. Zero is a valid timestamp.
    uint32_t excitationStartedAtUs;
};

// Owns the lifecycle and accepted profile, without accessing hardware or
// transport state. The caller serializes all operations in the control context
// and supplies current test authorization, including command ownership.
class MotionTestRunner
{
public:
    MotionTestRunner(
        const MotionCommandLimits& limits,
        uint32_t maxDurationMs)
        : limits_(limits),
          maxDurationMs_(maxDurationMs)
    {
    }

    MotionTestStartResult start(
        const MotionStepConfig& config,
        uint32_t nowMs,
        bool authorized)
    {
        if (status_.state == MotionTestState::RUNNING)
            return MotionTestStartResult::BUSY;

        if (!authorized)
            return MotionTestStartResult::NOT_AUTHORIZED;

        if (maxDurationMs_ > kMaxClockIntervalMs)
            return MotionTestStartResult::INVALID_PROFILE;

        const MotionStepProfile candidate(config, limits_, maxDurationMs_);
        if (!candidate.valid())
            return MotionTestStartResult::INVALID_PROFILE;

        profile_ = candidate;
        startedAtMs_ = nowMs;
        status_ = {
            MotionTestState::RUNNING,
            MotionTestAbortReason::NONE,
            false,
            0,
            profile_.durationMs(),
            0
        };
        return MotionTestStartResult::STARTED;
    }

    MotionCommand update(uint32_t nowMs, uint32_t nowUs, bool authorized)
    {
        if (status_.state != MotionTestState::RUNNING)
            return {};

        const uint32_t elapsedMs = nowMs - startedAtMs_;
        if (!observeElapsed(elapsedMs))
        {
            finishAborted(MotionTestAbortReason::CLOCK_DISCONTINUITY);
            return {};
        }

        // Revocation takes precedence over normal completion.
        if (!authorized)
        {
            finishAborted(MotionTestAbortReason::PERMISSION_LOST);
            return {};
        }

        const MotionStepSample sample = profile_.sample(elapsedMs);
        if (sample.phase == MotionStepPhase::COMPLETE)
        {
            status_.state = MotionTestState::COMPLETED;
            return {};
        }

        // Observe the first cycle actually emitting the excitation reference.
        // Never reconstruct a nominal phase boundary or replay skipped samples.
        if (sample.phase == MotionStepPhase::EXCITATION && !status_.excitationStarted)
        {
            status_.excitationStartedAtUs = nowUs;
            status_.excitationStarted = true;
        }

        return sample.command;
    }

    // Idempotent outside RUNNING; the first terminal result is retained.
    void abort(uint32_t nowMs)
    {
        terminateAt(nowMs, MotionTestAbortReason::OPERATOR_REQUEST);
    }

    // Selector changes revoke permission even outside a control cycle.
    void revokePermission(uint32_t nowMs)
    {
        terminateAt(nowMs, MotionTestAbortReason::PERMISSION_LOST);
    }

    MotionTestStatus status() const { return status_; }
    uint32_t maxDurationMs() const { return maxDurationMs_; }

private:
    void terminateAt(uint32_t nowMs, MotionTestAbortReason reason)
    {
        if (status_.state != MotionTestState::RUNNING)
            return;

        if (!observeElapsed(nowMs - startedAtMs_))
        {
            finishAborted(MotionTestAbortReason::CLOCK_DISCONTINUITY);
            return;
        }

        finishAborted(reason);
    }

    // Elapsed time uses modulo-2^32 subtraction. Restrict intervals to
    // half the counter range to reject ambiguous clock observations.
    static constexpr uint32_t kMaxClockIntervalMs = 0x7fffffffU;

    bool observeElapsed(uint32_t elapsedMs)
    {
        if (elapsedMs > kMaxClockIntervalMs || elapsedMs < status_.elapsedMs)
            return false;

        status_.elapsedMs = elapsedMs < status_.durationMs
            ? elapsedMs : status_.durationMs;
        return true;
    }

    void finishAborted(MotionTestAbortReason reason)
    {
        status_.state = MotionTestState::ABORTED;
        status_.abortReason = reason;
    }

    MotionCommandLimits limits_;
    uint32_t maxDurationMs_;
    MotionStepProfile profile_{};
    uint32_t startedAtMs_ = 0;
    MotionTestStatus status_{
        MotionTestState::IDLE, MotionTestAbortReason::NONE, false, 0, 0, 0
    };
};
