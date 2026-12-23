#pragma once

#include "MotionCommandArbiter.h"

enum class MotionTestRequestResult : uint8_t
{
    NO_REQUEST,
    QUEUED,
    STARTED,
    BUSY,
    NOT_AVAILABLE,
    NOT_AUTHORIZED,
    INVALID_PROFILE,
    EXPIRED
};

// Single-slot handoff, not a persistent configuration or a retry queue.
// Producer and consumer run serially in the same cooperative loop.
class MotionTestStartHandoff
{
public:
    explicit MotionTestStartHandoff(uint32_t maxWaitMs)
        : maxWaitMs_(maxWaitMs)
    {
    }

    MotionTestRequestResult submit(
        const MotionStepConfig& config,
        uint32_t receivedAtMs,
        const MotionCommandArbiter& arbiter,
        bool robotActive,
        bool captureFlight = false)
    {
        if (arbiter.maxTestDurationMs() == 0)
            return MotionTestRequestResult::NOT_AVAILABLE;
        if (pending_ || arbiter.testStatus().state == MotionTestState::RUNNING)
            return MotionTestRequestResult::BUSY;
        if (arbiter.selection() != MotionSourceSelection::TEST || !robotActive)
            return MotionTestRequestResult::NOT_AUTHORIZED;

        config_ = config;
        captureFlight_ = captureFlight;
        receivedAtMs_ = receivedAtMs;
        pending_ = true;
        return MotionTestRequestResult::QUEUED;
    }

    // Read before consume() in the same serialized control context.
    bool pendingCaptureRequested() const { return pending_ && captureFlight_; }

    // One attempt only, after this cycle's safety evaluation.
    MotionTestRequestResult consume(
        MotionCommandArbiter& arbiter,
        uint32_t nowMs,
        bool robotActive)
    {
        if (!pending_)
            return MotionTestRequestResult::NO_REQUEST;
        pending_ = false;

        if (nowMs - receivedAtMs_ > maxWaitMs_)
            return MotionTestRequestResult::EXPIRED;

        switch (arbiter.startTest(config_, nowMs, robotActive))
        {
        case MotionTestStartResult::STARTED:
            return MotionTestRequestResult::STARTED;
        case MotionTestStartResult::BUSY:
            return MotionTestRequestResult::BUSY;
        case MotionTestStartResult::NOT_AUTHORIZED:
            return MotionTestRequestResult::NOT_AUTHORIZED;
        case MotionTestStartResult::INVALID_PROFILE:
            return MotionTestRequestResult::INVALID_PROFILE;
        }
        return MotionTestRequestResult::INVALID_PROFILE;
    }

private:
    const uint32_t maxWaitMs_;
    MotionStepConfig config_{};
    uint32_t receivedAtMs_ = 0;
    bool pending_ = false;
    bool captureFlight_ = false;
};
