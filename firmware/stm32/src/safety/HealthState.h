#pragma once

#include <cstdint>
#include "common/EnumValue.h"

// Preserve the control enum's underlying type and publish its numeric wire codes.
#define TARI_HEALTH_STATE_VALUES(X) \
    X(OK, 0) \
    X(UNAVAILABLE, 1) \
    X(FAULT, 2)

#define TARI_HEALTH_STATE_ENUM(name, value) name = value,
enum class HealthState
{
    TARI_HEALTH_STATE_VALUES(TARI_HEALTH_STATE_ENUM)
};
#undef TARI_HEALTH_STATE_ENUM

#define TARI_HEALTH_STATE_METADATA(name, value) \
    {static_cast<uint8_t>(HealthState::name), #name},
inline constexpr EnumValue<uint8_t> kHealthStateValues[] = {
    TARI_HEALTH_STATE_VALUES(TARI_HEALTH_STATE_METADATA)
};
#undef TARI_HEALTH_STATE_METADATA
#undef TARI_HEALTH_STATE_VALUES
