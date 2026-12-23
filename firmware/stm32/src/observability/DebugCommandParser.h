#pragma once

#include "DebugCommandRegistry.h"
#include "MotionStepCommandParser.h"
#include "control/ControlParameterRegistry.h"
#include <cstddef>
#include <cstring>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cerrno>

class DebugCommandParser
{
public:
    ParsedDebugCommand push(char c)
    {
        ParsedDebugCommand result{};

        if (c == '\r')
            return result;

        if (c == '\n')
        {
            if (overflow_)
            {
                result.status = DebugParseStatus::OVERFLOW;
                reset();
                return result;
            }

            buffer_[length_] = '\0';

            const std::size_t tokenLength = std::strcspn(buffer_, " ");
            if (!result.commandId.assign(buffer_, tokenLength))
            {
                result.status = DebugParseStatus::INVALID_COMMAND;
                reset();
                return result;
            }

            const auto* descriptor =
                findDebugCommand(result.commandId.name());
            if (!descriptor)
            {
                result.status = DebugParseStatus::INVALID_COMMAND;
                reset();
                return result;
            }

            result.type = descriptor->command;
            switch (descriptor->arguments)
            {
            case DebugArgumentType::NONE:
                result.status = buffer_[tokenLength] == '\0'
                    ? DebugParseStatus::OK
                    : DebugParseStatus::INVALID_ARGUMENTS;
                break;
            case DebugArgumentType::NAMED_PARAMETERS:
                result.status = parseNamedArguments(buffer_ + tokenLength, result)
                    ? DebugParseStatus::OK
                    : DebugParseStatus::INVALID_ARGUMENTS;
                break;
            default:
                result.status = DebugParseStatus::INVALID_ARGUMENTS;
                break;
            }

            reset();
            return result;
        }

        if (overflow_)
            return result;

        if (length_ >= kBufferSize - 1)
        {
            overflow_ = true;
            return result;
        }

        buffer_[length_++] = c;

        return result;
    }
    bool hasPendingInput() const
    {
        return length_ != 0 || overflow_;
    }

    bool overflowed() const { return overflow_; }

    void reset()
    {
        length_ = 0;
        overflow_ = false;
        buffer_[0] = '\0';
    }

private:
    static constexpr std::size_t kBufferSize = 256;

    char buffer_[kBufferSize]{};
    std::size_t length_ = 0;
    bool overflow_ = false;

    static bool parseNamedArguments(char* args, ParsedDebugCommand& result)
    {
        switch (result.type)
        {
        case DebugCommand::SET_PARAMS:
            return parseSetParams(args, result);
        case DebugCommand::START_MOTION_TEST:
            return parseMotionStepConfig(args, result.motionStep, result.captureFlight);
        default:
            return false;
        }
    }

    static bool parseSetParams(
        char* args,
        ParsedDebugCommand& result)
    {
        char* p = args;

        while (*p != '\0')
        {
            while (*p == ' ')
                ++p;

            if (*p == '\0')
                break;

            char* name = p;

            while (*p != '\0' && *p != '=' && *p != ' ')
                ++p;

            if (*p != '=')
                return false;

            *p++ = '\0';

            const auto* descriptor = findControlParameter(name);
            if (!descriptor || (result.paramsMask & descriptor->mask) != 0)
                return false;

            if (*p == '\0')
                return false;

            char* end = nullptr;
            errno = 0;

            const float value = std::strtof(p, &end);

            if (end == p || errno == ERANGE || !std::isfinite(value))
                return false;

            if (*end != '\0' && *end != ' ')
                return false;

            result.params.*(descriptor->member) = value;
            result.paramsMask |= descriptor->mask;

            p = end;
        }

        return result.paramsMask != 0;
    }
};
