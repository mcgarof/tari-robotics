#pragma once

#include "control/MotionStepProfile.h"
#include <cerrno>
#include <cmath>
#include <cstdlib>
#include <cstring>
#include <cstdint>

namespace motion_step_command_detail
{
inline bool parseDuration(const char* value, uint32_t& result)
{
    if (*value == '\0')
        return false;

    uint32_t duration = 0;
    for (; *value; ++value)
    {
        if (*value < '0' || *value > '9')
            return false;
        const uint32_t digit = static_cast<uint32_t>(*value - '0');
        if (duration > (UINT32_MAX - digit) / 10u)
            return false;
        duration = duration * 10u + digit;
    }
    result = duration;
    return true;
}

inline bool parseReference(const char* value, float& result)
{
    // Accept decimal numbers (including scientific notation), not whitespace,
    // hexadecimal floats, infinities or NaNs.
    for (const char* p = value; *p; ++p)
    {
        if (!(*p >= '0' && *p <= '9') &&
            *p != '+' && *p != '-' && *p != '.' && *p != 'e' && *p != 'E')
            return false;
    }
    char* end = nullptr;
    errno = 0;
    const float reference = std::strtof(value, &end);
    if (end == value || *end || errno == ERANGE || !std::isfinite(reference))
        return false;

    result = reference;
    return true;
}
}

// Syntax and representation only. The experiment runner validates physical
// reference bounds and total duration at admission.
inline bool parseMotionStepConfig(char* args, MotionStepConfig& config, bool& captureFlight)
{
    using namespace motion_step_command_detail;
    MotionStepConfig candidate{};
    bool candidateCapture = false;
    uint8_t seen = 0;
    char* p = args;
    while (*p)
    {
        while (*p == ' ')
            ++p;
        if (!*p)
            break;

        char* name = p;
        while (*p && *p != ' ' && *p != '=')
            ++p;
        if (*p != '=')
            return false;
        *p++ = '\0';

        char* value = p;
        while (*p && *p != ' ')
            ++p;
        if (*p)
            *p++ = '\0';

        uint8_t bit = 0;
        bool valid = false;
        if (std::strcmp(name, "profile") == 0)
        {
            bit = 1u << 5;
            // Explicit wire discriminator. Only STEP is implemented today.
            valid = std::strcmp(value, "STEP") == 0;
        }
        else if (std::strcmp(name, "capture") == 0)
        {
            bit = 1u << 6;
            // An omitted or zero flag preserves the manual recorder workflow.
            candidateCapture = std::strcmp(value, "1") == 0;
            valid = candidateCapture || std::strcmp(value, "0") == 0;
        }
        else if (std::strcmp(name, "velocity") == 0)
        {
            bit = 1u << 0;
            valid = parseReference(value, candidate.target.velocity);
        }
        else if (std::strcmp(name, "steering") == 0)
        {
            bit = 1u << 1;
            valid = parseReference(value, candidate.target.steering);
        }
        else if (std::strcmp(name, "baseline_ms") == 0)
        {
            bit = 1u << 2;
            valid = parseDuration(value, candidate.baselineMs);
        }
        else if (std::strcmp(name, "excitation_ms") == 0)
        {
            bit = 1u << 3;
            valid = parseDuration(value, candidate.excitationMs);
        }
        else if (std::strcmp(name, "recovery_ms") == 0)
        {
            bit = 1u << 4;
            valid = parseDuration(value, candidate.recoveryMs);
        }

        if (!valid || (seen & bit))
            return false;
        seen |= bit;
    }

    if ((seen & 0x3fu) != 0x3fu)
        return false;
    config = candidate;
    captureFlight = candidateCapture;
    return true;
}
