#pragma once

#include "control/MotionTestStartHandoff.h"
#include "DebugTerminalResponse.h"

inline DebugError motionTestStartError(MotionTestRequestResult result)
{
    switch (result)
    {
    case MotionTestRequestResult::STARTED:
        return DebugError::NONE;
    case MotionTestRequestResult::BUSY:
    case MotionTestRequestResult::NOT_AUTHORIZED:
    case MotionTestRequestResult::EXPIRED:
        return DebugError::INVALID_STATE;
    case MotionTestRequestResult::INVALID_PROFILE:
        return DebugError::INVALID_VALUE;
    case MotionTestRequestResult::NOT_AVAILABLE:
        return DebugError::NOT_AVAILABLE;
    default:
        return DebugError::INTERNAL_ERROR;
    }
}
