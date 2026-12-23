#pragma once
#include <cstdio>
#include <cstddef>
#include "observability/DebugCommandRegistry.h"

enum class DebugError { NONE, INVALID_COMMAND, INVALID_ARGUMENTS, OVERFLOW, INVALID_STATE, INVALID_VALUE, NOT_AVAILABLE, INTERNAL_ERROR };
inline const char* debugCommandName(DebugCommand command)
{
    const auto* descriptor = findDebugCommand(command);
    return descriptor ? descriptor->name : "UNKNOWN";
}
inline const char* debugErrorName(DebugError error)
{
    switch (error)
    {
    case DebugError::INVALID_COMMAND: return "INVALID_COMMAND";
    case DebugError::INVALID_ARGUMENTS: return "INVALID_ARGUMENTS";
    case DebugError::OVERFLOW: return "OVERFLOW";
    case DebugError::INVALID_STATE: return "INVALID_STATE";
    case DebugError::INVALID_VALUE: return "INVALID_VALUE";
    case DebugError::NOT_AVAILABLE: return "NOT_AVAILABLE";
    case DebugError::INTERNAL_ERROR: return "INTERNAL_ERROR";
    default: return "INTERNAL_ERROR";
    }
}
inline std::size_t serializeDebugTerminal(const DebugCommandId& commandId, DebugError error,
    std::size_t count, char* buffer, std::size_t capacity)
{
    if (!buffer || !capacity) return 0;
    const int n = error == DebugError::NONE
        ? std::snprintf(buffer, capacity, "OK %s %lu\n", commandId.name(), static_cast<unsigned long>(count))
        : std::snprintf(buffer, capacity, "ERROR %s %s %lu\n", commandId.name(), debugErrorName(error), static_cast<unsigned long>(count));
    return n > 0 && static_cast<std::size_t>(n) < capacity ? static_cast<std::size_t>(n) : 0;
}

inline std::size_t serializeDebugTerminal(DebugCommand command, DebugError error,
    std::size_t count, char* buffer, std::size_t capacity)
{
    DebugCommandId commandId;
    const char* name = debugCommandName(command);
    commandId.assign(name, std::strlen(name));
    return serializeDebugTerminal(commandId, error, count, buffer, capacity);
}
