#include "ControlParamsValidator.h"

#include <cmath>

#include "ControlParameterRegistry.h"

namespace
{
bool satisfiesBound(float value, const ControlParameterBound& bound, bool minimum)
{
    switch (bound.kind)
    {
        case ControlParameterBoundKind::NONE:
            return true;
        case ControlParameterBoundKind::INCLUSIVE:
            return minimum ? value >= bound.value : value <= bound.value;
        case ControlParameterBoundKind::EXCLUSIVE:
            return minimum ? value > bound.value : value < bound.value;
    }

    return false;
}
}

ControlParamsValidationError validateControlParams(
    const ControlParams& params)
{
    // Preserve NON_FINITE precedence over OUT_OF_RANGE across all fields.
    for (const auto& descriptor : controlParameterRegistry())
    {
        if (!std::isfinite(params.*(descriptor.member)))
            return ControlParamsValidationError::NON_FINITE;
    }

    for (const auto& descriptor : controlParameterRegistry())
    {
        const float value = params.*(descriptor.member);
        if (!satisfiesBound(value, descriptor.minimum, true) ||
            !satisfiesBound(value, descriptor.maximum, false))
            return ControlParamsValidationError::OUT_OF_RANGE;
    }

    return ControlParamsValidationError::NONE;
}
