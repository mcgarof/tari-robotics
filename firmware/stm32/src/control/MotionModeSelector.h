#pragma once

#include "MotionSourceSelection.h"
#include <cstdint>

// Debounce a single bistable contact. The caller maps the physical input
// to testRequested: false = open/NORMAL, true = closed/TEST.
class MotionModeSelector
{
public:
    MotionSourceSelection update(bool testRequested, uint32_t nowMs)
    {
        if (!observed_ || testRequested != rawTestRequested_)
        {
            observed_ = true;
            rawTestRequested_ = testRequested;
            stableSinceMs_ = nowMs;
            selection_ = MotionSourceSelection::UNAVAILABLE;
        }

        // Revoke the previous selection immediately, but require continuous
        // observed stability before accepting either new position.
        if (selection_ == MotionSourceSelection::UNAVAILABLE &&
            static_cast<uint32_t>(nowMs - stableSinceMs_) >= kDebounceMs)
        {
            selection_ = rawTestRequested_
                ? MotionSourceSelection::TEST
                : MotionSourceSelection::NORMAL;
        }

        return selection_;
    }

    MotionSourceSelection selection() const { return selection_; }

private:
    static constexpr uint32_t kDebounceMs = 30;

    bool observed_ = false;
    bool rawTestRequested_ = false;
    uint32_t stableSinceMs_ = 0;
    MotionSourceSelection selection_ = MotionSourceSelection::UNAVAILABLE;
};
