#pragma once

#include <optional>

#include "control/MotionTestStartHandoff.h"

// Owns only the association between an admitted motion test and its buffers.
// All calls are serialized by the main loop, not an independent executor.
class MotionTestFlightCapture
{
public:
    template<typename FastRecorder, typename SlowRecorder>
    bool onStartResult(MotionTestRequestResult result, bool requested,
        FastRecorder& fast, SlowRecorder& slow)
    {
        if (result != MotionTestRequestResult::STARTED || !requested)
            return false;

        fast.rearm();
        slow.rearm();
        frozenStatus_.reset();
        active_ = true;
        return true;
    }

    template<typename FastRecorder, typename SlowRecorder>
    bool finishIfTerminal(const MotionTestStatus& status,
        FastRecorder& fast, SlowRecorder& slow)
    {
        if (!active_ ||
            (status.state != MotionTestState::COMPLETED &&
             status.state != MotionTestState::ABORTED))
            return false;

        // Idempotent even if the existing fault path froze either buffer.
        fast.freeze();
        slow.freeze();
        frozenStatus_ = status;
        active_ = false;
        return true;
    }

    bool active() const { return active_; }

    // The existing frozen data must not acquire the status of a later
    // unrelated test. Manual destructive operations invalidate association.
    std::optional<MotionTestStatus> frozenStatus() const { return frozenStatus_; }
    void invalidateFrozenCapture() { frozenStatus_.reset(); }

private:
    bool active_ = false;
    std::optional<MotionTestStatus> frozenStatus_;
};
