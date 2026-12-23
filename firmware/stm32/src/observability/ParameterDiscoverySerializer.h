#pragma once

#include <cmath>
#include <cstddef>
#include <cstdio>

#include "control/ControlParameterRegistry.h"

namespace parameter_discovery_detail
{
inline const char* boundKindName(ControlParameterBoundKind kind)
{
    switch (kind)
    {
    case ControlParameterBoundKind::NONE: return "NONE";
    case ControlParameterBoundKind::INCLUSIVE: return "INCLUSIVE";
    case ControlParameterBoundKind::EXCLUSIVE: return "EXCLUSIVE";
    default: return nullptr;
    }
}

inline bool formatBound(const ControlParameterBound& bound,
    char* buffer, std::size_t capacity)
{
    if (bound.kind == ControlParameterBoundKind::NONE)
    {
        if (capacity < 2) return false;
        buffer[0] = '-';
        buffer[1] = '\0';
        return true;
    }

    if (!std::isfinite(bound.value))
        return false;

    const int n = std::snprintf(buffer, capacity, "%.9g",
        static_cast<double>(bound.value));
    return n > 0 && static_cast<std::size_t>(n) < capacity;
}
}

// One static descriptor per record. Nine significant digits preserve float32
// round-trip precision, including small nonzero bounds.
inline std::size_t serializeControlParameterDescriptor(
    const ControlParameterDescriptor& descriptor, char* buffer, std::size_t capacity)
{
    if (!buffer || !capacity)
        return 0;

    buffer[0] = '\0';
    if (!descriptor.name || !descriptor.unit || !std::isfinite(descriptor.bootDefault))
        return 0;

    const char* minimumKind = parameter_discovery_detail::boundKindName(descriptor.minimum.kind);
    const char* maximumKind = parameter_discovery_detail::boundKindName(descriptor.maximum.kind);
    char minimum[24]{};
    char maximum[24]{};
    if (!minimumKind || !maximumKind ||
        !parameter_discovery_detail::formatBound(descriptor.minimum, minimum, sizeof(minimum)) ||
        !parameter_discovery_detail::formatBound(descriptor.maximum, maximum, sizeof(maximum)))
        return 0;

    const int n = std::snprintf(buffer, capacity,
        "PARAM_DESC,1,%s,FLOAT32,%s,%.9g,%s,%s,%s,%s\n",
        descriptor.name, descriptor.unit, static_cast<double>(descriptor.bootDefault),
        minimumKind, minimum, maximumKind, maximum);
    if (n <= 0 || static_cast<std::size_t>(n) >= capacity)
    {
        buffer[0] = '\0';
        return 0;
    }

    return static_cast<std::size_t>(n);
}
