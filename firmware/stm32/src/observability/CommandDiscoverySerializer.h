#pragma once

#include <cstddef>
#include <cstdio>

#include "observability/DebugCommandRegistry.h"

namespace command_discovery_detail
{
inline const char* categoryName(DebugCommandCategory category)
{
    switch (category)
    {
    case DebugCommandCategory::SYSTEM: return "SYSTEM";
    case DebugCommandCategory::PARAMETERS: return "PARAMETERS";
    case DebugCommandCategory::DIAGNOSTICS: return "DIAGNOSTICS";
    case DebugCommandCategory::EVENTS: return "EVENTS";
    case DebugCommandCategory::FLIGHT_RECORDER: return "FLIGHT_RECORDER";
    default: return nullptr;
    }
}

inline const char* accessName(DebugCommandAccess access)
{
    switch (access)
    {
    case DebugCommandAccess::READ_ONLY: return "READ_ONLY";
    case DebugCommandAccess::STATE_CHANGING: return "STATE_CHANGING";
    case DebugCommandAccess::DESTRUCTIVE: return "DESTRUCTIVE";
    default: return nullptr;
    }
}

inline const char* argumentsName(DebugArgumentType arguments)
{
    switch (arguments)
    {
    case DebugArgumentType::NONE: return "NONE";
    case DebugArgumentType::NAMED_PARAMETERS: return "NAMED_PARAMETERS";
    default: return nullptr;
    }
}
}

// Serialize exactly one registry entry. Never return a truncated record length.
inline std::size_t serializeCommandDescriptor(
    const DebugCommandDescriptor& descriptor, char* buffer, std::size_t capacity)
{
    if (!buffer || !capacity || !descriptor.name)
        return 0;

    const char* category = command_discovery_detail::categoryName(descriptor.category);
    const char* access = command_discovery_detail::accessName(descriptor.access);
    const char* arguments = command_discovery_detail::argumentsName(descriptor.arguments);
    if (!category || !access || !arguments)
        return 0;

    const int n = std::snprintf(buffer, capacity, "CMD,1,%s,%s,%s,%s\n",
        descriptor.name, category, access, arguments);
    return n > 0 && static_cast<std::size_t>(n) < capacity
        ? static_cast<std::size_t>(n) : 0;
}
