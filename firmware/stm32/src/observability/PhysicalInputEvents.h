#pragma once

#include "control/MotionSourceSelection.h"
#include "observability/EventRecorder.h"

class PhysicalInputEvents
{
public:
    // Call once per SafetyInputs update. Reset is already a one-cycle pulse.
    template<std::size_t Capacity>
    void observe(uint32_t timestampUs, bool enableRequested, bool resetRequested,
        EventRecorder<Capacity>& recorder)
    {
        if (initialized_ && enableRequested != previousEnable_)
        {
            recorder.record(timestampUs,
                enableRequested ? EventId::ENABLE_ON : EventId::ENABLE_OFF,
                EventSeverity::INFO);
        }
        previousEnable_ = enableRequested;
        initialized_ = true;

        if (resetRequested)
            recorder.record(timestampUs, EventId::SAFETY_RESET_PRESSED, EventSeverity::INFO);
    }

    template<std::size_t Capacity>
    void observeSelector(uint32_t timestampUs, MotionSourceSelection position,
        EventRecorder<Capacity>& recorder)
    {
        // Keep the last accepted position through contact bounce.
        if (position == MotionSourceSelection::UNAVAILABLE || position == lastStablePosition_)
            return;

        if (lastStablePosition_ != MotionSourceSelection::UNAVAILABLE)
        {
            recorder.record(timestampUs,
                position == MotionSourceSelection::TEST
                    ? EventId::MOTION_MODE_TEST : EventId::MOTION_MODE_NORMAL,
                EventSeverity::INFO);
        }
        lastStablePosition_ = position;
    }

private:
    bool initialized_ = false;
    bool previousEnable_ = false;
    MotionSourceSelection lastStablePosition_ = MotionSourceSelection::UNAVAILABLE;
};
