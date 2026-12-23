#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

#include "control/BalanceController.h"
#include "control/MotionStepProfile.h"

enum class DebugCommand
{
    NONE,
    DUMP_EVENTS,
    DUMP_FAST,
    DUMP_SLOW,
    CLEAR_FLIGHT,
    REARM_FLIGHT,
    SNAPSHOT_FAST,
    SNAPSHOT_SLOW,
    GET_PARAMS,
    SET_PARAMS,
    GET_CAN_STATS,
    EVENTS_ON,
    EVENTS_OFF,
    GET_COMMANDS,
    GET_PARAM_DESCRIPTORS,
    GET_FIRMWARE_INFO,
    GET_RECORD_SCHEMAS,
    GET_FLIGHT_STATUS,
    GET_MOTION_TEST_STATUS,
    START_MOTION_TEST,
    ABORT_MOTION_TEST,
    GET_ROBOT_STATUS,
    GET_MOTOR_STATUS,
    COUNT // Sentinel; not a wire command.
};

enum class DebugParseStatus
{
    INCOMPLETE,
    OK,
    INVALID_COMMAND,
    INVALID_ARGUMENTS,
    OVERFLOW
};

// Bounded, owned identifier; never truncate or echo an unsafe token.
class DebugCommandId
{
public:
    static constexpr std::size_t kMaxLength = 32;

    bool assign(const char* token, std::size_t length)
    {
        name_[0] = '\0';
        if (!token || length == 0 || length > kMaxLength)
            return false;

        for (std::size_t i = 0; i < length; ++i)
        {
            const char c = token[i];
            const bool letter = (c >= 'A' && c <= 'Z') ||
                (c >= 'a' && c <= 'z');
            if (!letter && !(i != 0 && ((c >= '0' && c <= '9') || c == '_')))
                return false;
        }

        std::memcpy(name_, token, length);
        name_[length] = '\0';
        return true;
    }

    const char* name() const { return name_[0] ? name_ : "UNKNOWN"; }

private:
    char name_[kMaxLength + 1]{};
};

struct ParsedDebugCommand
{
    DebugCommand type = DebugCommand::NONE;
    DebugParseStatus status = DebugParseStatus::INCOMPLETE;

    ControlParams params{};
    uint16_t paramsMask = 0;
    DebugCommandId commandId{};
    MotionStepConfig motionStep{};
    bool captureFlight = false;
    // Set by the serial coordinator when a complete frame is received.
    uint32_t receivedAtMs = 0;
};
