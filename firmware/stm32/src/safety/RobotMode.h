#pragma once

#include <cstdint>
#include "common/EnumValue.h"

// Preserve the control enum's underlying type and publish its numeric wire codes.
#define TARI_ROBOT_MODE_VALUES(X) \
    X(BOOT, 0) \
    X(IDLE, 1) \
    X(ACTIVE, 2) \
    X(SAFE_STOP, 3) \
    X(FAULT, 4)

#define TARI_ROBOT_MODE_ENUM(name, value) name = value,
enum class RobotMode
{
    TARI_ROBOT_MODE_VALUES(TARI_ROBOT_MODE_ENUM)
};
#undef TARI_ROBOT_MODE_ENUM

#define TARI_ROBOT_MODE_METADATA(name, value) \
    {static_cast<uint8_t>(RobotMode::name), #name},
inline constexpr EnumValue<uint8_t> kRobotModeValues[] = {
    TARI_ROBOT_MODE_VALUES(TARI_ROBOT_MODE_METADATA)
};
#undef TARI_ROBOT_MODE_METADATA
#undef TARI_ROBOT_MODE_VALUES
