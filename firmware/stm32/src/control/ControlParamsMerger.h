#pragma once

#include <cstdint>
#include "ControlParameterRegistry.h"
#include "ControlParamsValidator.h"

inline bool mergeControlParams(
    const ControlParams& current,
    const ControlParams& requested,
    uint16_t mask,
    ControlParams& updated)
{
    constexpr uint16_t kValidMask = controlParameterMask();

    if (mask == 0 || (mask & ~kValidMask) != 0)
        return false;

    ControlParams candidate = current;

    // Apply only the parameters selected by the mask.
    for (const auto& descriptor : controlParameterRegistry())
    {
        if (mask & descriptor.mask)
            candidate.*(descriptor.member) = requested.*(descriptor.member);
    }

    if (validateControlParams(candidate) !=
        ControlParamsValidationError::NONE)
        return false;

    updated = candidate;
    return true;
}
