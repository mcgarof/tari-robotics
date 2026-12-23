#pragma once

#include <cstddef>
#include <cstring>

#include "ParsedDebugCommand.h"

enum class DebugCommandCategory
{
    SYSTEM,
    PARAMETERS,
    DIAGNOSTICS,
    EVENTS,
    FLIGHT_RECORDER
};

// Descriptive metadata only; execution and safety checks remain in the dispatcher.
enum class DebugCommandAccess
{
    READ_ONLY,
    STATE_CHANGING,
    DESTRUCTIVE
};

enum class DebugArgumentType
{
    NONE,
    NAMED_PARAMETERS
};

struct DebugCommandDescriptor
{
    DebugCommand command;
    const char* name;
    DebugCommandCategory category;
    DebugCommandAccess access;
    DebugArgumentType arguments;
};

constexpr std::size_t kDebugCommandCount =
    static_cast<std::size_t>(DebugCommand::COUNT) - 1;

namespace debug_command_registry_detail
{
// C++11-compatible compile-time check: each supported enum occurs exactly once.
constexpr bool orderedCommands(const DebugCommandDescriptor* descriptors,
    std::size_t count, std::size_t index = 0)
{
    return index == count ||
        (static_cast<std::size_t>(descriptors[index].command) == index + 1 &&
            orderedCommands(descriptors, count, index + 1));
}
}

// One immutable table, shared by parser, terminal serializer and future discovery.
inline const DebugCommandDescriptor (&debugCommandRegistry())[kDebugCommandCount]
{
    using Category = DebugCommandCategory;
    using Access = DebugCommandAccess;
    using Arguments = DebugArgumentType;

    static constexpr DebugCommandDescriptor descriptors[] = {
        {DebugCommand::DUMP_EVENTS, "DUMP_EVENTS", Category::EVENTS,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::DUMP_FAST, "DUMP_FAST", Category::FLIGHT_RECORDER,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::DUMP_SLOW, "DUMP_SLOW", Category::FLIGHT_RECORDER,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::CLEAR_FLIGHT, "CLEAR_FLIGHT", Category::FLIGHT_RECORDER,
            Access::DESTRUCTIVE, Arguments::NONE},
        {DebugCommand::REARM_FLIGHT, "REARM_FLIGHT", Category::FLIGHT_RECORDER,
            Access::DESTRUCTIVE, Arguments::NONE},
        {DebugCommand::SNAPSHOT_FAST, "SNAPSHOT_FAST", Category::FLIGHT_RECORDER,
            Access::STATE_CHANGING, Arguments::NONE},
        {DebugCommand::SNAPSHOT_SLOW, "SNAPSHOT_SLOW", Category::FLIGHT_RECORDER,
            Access::STATE_CHANGING, Arguments::NONE},
        {DebugCommand::GET_PARAMS, "GET_PARAMS", Category::PARAMETERS,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::SET_PARAMS, "SET_PARAMS", Category::PARAMETERS,
            Access::STATE_CHANGING, Arguments::NAMED_PARAMETERS},
        {DebugCommand::GET_CAN_STATS, "GET_CAN_STATS", Category::DIAGNOSTICS,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::EVENTS_ON, "EVENTS_ON", Category::EVENTS,
            Access::STATE_CHANGING, Arguments::NONE},
        {DebugCommand::EVENTS_OFF, "EVENTS_OFF", Category::EVENTS,
            Access::STATE_CHANGING, Arguments::NONE},
        {DebugCommand::GET_COMMANDS, "GET_COMMANDS", Category::SYSTEM,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::GET_PARAM_DESCRIPTORS, "GET_PARAM_DESCRIPTORS", Category::PARAMETERS,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::GET_FIRMWARE_INFO, "GET_FIRMWARE_INFO", Category::SYSTEM,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::GET_RECORD_SCHEMAS, "GET_RECORD_SCHEMAS", Category::SYSTEM,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::GET_FLIGHT_STATUS, "GET_FLIGHT_STATUS", Category::FLIGHT_RECORDER,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::GET_MOTION_TEST_STATUS, "GET_MOTION_TEST_STATUS", Category::DIAGNOSTICS,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::START_MOTION_TEST, "START_MOTION_TEST", Category::DIAGNOSTICS,
            Access::STATE_CHANGING, Arguments::NAMED_PARAMETERS},
        {DebugCommand::ABORT_MOTION_TEST, "ABORT_MOTION_TEST", Category::DIAGNOSTICS,
            Access::STATE_CHANGING, Arguments::NONE},
        {DebugCommand::GET_ROBOT_STATUS, "GET_ROBOT_STATUS", Category::DIAGNOSTICS,
            Access::READ_ONLY, Arguments::NONE},
        {DebugCommand::GET_MOTOR_STATUS, "GET_MOTOR_STATUS", Category::DIAGNOSTICS,
            Access::READ_ONLY, Arguments::NONE}
    };

    static_assert(sizeof(descriptors) / sizeof(descriptors[0]) == kDebugCommandCount,
        "Every supported debug command must have a descriptor");
    static_assert(debug_command_registry_detail::orderedCommands(
        descriptors, kDebugCommandCount), "Debug descriptors must follow enum order");

    return descriptors;
}

inline const DebugCommandDescriptor* findDebugCommand(DebugCommand command)
{
    const auto index = static_cast<std::size_t>(command);
    if (index == 0 || index > kDebugCommandCount)
        return nullptr;

    return &debugCommandRegistry()[index - 1];
}

inline const DebugCommandDescriptor* findDebugCommand(const char* name)
{
    if (!name)
        return nullptr;

    for (const auto& descriptor : debugCommandRegistry())
    {
        if (std::strcmp(descriptor.name, name) == 0)
            return &descriptor;
    }

    return nullptr;
}
