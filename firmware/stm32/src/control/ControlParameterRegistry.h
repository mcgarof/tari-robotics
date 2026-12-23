#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

#include "BalanceController.h"

enum class ControlParameterBoundKind
{
    NONE,
    INCLUSIVE,
    EXCLUSIVE
};

struct ControlParameterBound
{
    ControlParameterBoundKind kind;
    float value; // Ignored when kind is NONE.
};

struct ControlParameterDescriptor
{
    const char* name;
    float ControlParams::*member;
    uint16_t mask;
    const char* unit;
    float bootDefault;
    ControlParameterBound minimum;
    ControlParameterBound maximum;
};

namespace control_parameter_registry_detail
{
constexpr ControlParameterBound kUnbounded{ControlParameterBoundKind::NONE, 0.0f};
constexpr ControlParameterBound kNonNegative{ControlParameterBoundKind::INCLUSIVE, 0.0f};
constexpr ControlParameterBound kPositive{ControlParameterBoundKind::EXCLUSIVE, 0.0f};

// Bounds describe the current firmware validation policy, not safe tuning ranges.
// Every parameter must also be finite. Units are ASCII wire tokens.
inline constexpr ControlParameterDescriptor kDescriptors[] = {
    {"kpBalance", &ControlParams::kpBalance, 1u << 0, "Nm/rad",
        0.0f, kUnbounded, kUnbounded},
    {"kdBalance", &ControlParams::kdBalance, 1u << 1, "Nm/(rad/s)",
        0.0f, kUnbounded, kUnbounded},
    {"kpSpeed", &ControlParams::kpSpeed, 1u << 2, "Nm/(m/s)",
        0.0f, kUnbounded, kUnbounded},
    {"kiSpeed", &ControlParams::kiSpeed, 1u << 3, "Nm/m",
        0.0f, kUnbounded, kUnbounded},
    {"maxSpeedIntegralTorque", &ControlParams::maxSpeedIntegralTorque, 1u << 4, "Nm",
        0.0f, kNonNegative, kUnbounded},
    {"kpYaw", &ControlParams::kpYaw, 1u << 5, "Nm/rad",
        0.0f, kUnbounded, kUnbounded},
    {"kdYaw", &ControlParams::kdYaw, 1u << 6, "Nm/(rad/s)",
        0.0f, kUnbounded, kUnbounded},
    {"wheelRadius", &ControlParams::wheelRadius, 1u << 7, "m",
        0.08255f, kPositive, kUnbounded}, // Initial value, TBV.
    {"maxTorque", &ControlParams::maxTorque, 1u << 8, "Nm",
        5.0f, kPositive, kUnbounded} // Initial value, TBV.
};

constexpr bool validMappings()
{
    uint16_t used = 0;
    for (const auto& descriptor : kDescriptors)
    {
        if (!descriptor.mask || (descriptor.mask & (descriptor.mask - 1u)) ||
            (used & descriptor.mask) || !descriptor.member)
            return false;
        used |= descriptor.mask;
    }

    for (std::size_t i = 0; i < sizeof(kDescriptors) / sizeof(kDescriptors[0]); ++i)
        for (std::size_t j = i + 1; j < sizeof(kDescriptors) / sizeof(kDescriptors[0]); ++j)
            if (kDescriptors[i].member == kDescriptors[j].member)
                return false;

    return true;
}
}

constexpr std::size_t kControlParameterCount =
    sizeof(control_parameter_registry_detail::kDescriptors) /
    sizeof(control_parameter_registry_detail::kDescriptors[0]);

constexpr auto& controlParameterRegistry()
{
    return control_parameter_registry_detail::kDescriptors;
}

constexpr uint16_t controlParameterMask()
{
    uint16_t mask = 0;
    for (const auto& descriptor : controlParameterRegistry())
        mask |= descriptor.mask;
    return mask;
}

static_assert(control_parameter_registry_detail::validMappings(),
    "Control parameter masks and members must be unique");
static_assert(controlParameterMask() == 0x01FF,
    "Preserve the existing control parameter masks");

inline const ControlParameterDescriptor* findControlParameter(const char* name)
{
    if (!name)
        return nullptr;

    for (const auto& descriptor : controlParameterRegistry())
        if (std::strcmp(name, descriptor.name) == 0)
            return &descriptor;

    return nullptr;
}

// Defaults are explicit boot configuration, not aggregate initialization defaults.
constexpr ControlParams defaultControlParams()
{
    ControlParams params{};
    for (const auto& descriptor : controlParameterRegistry())
        params.*(descriptor.member) = descriptor.bootDefault;
    return params;
}
