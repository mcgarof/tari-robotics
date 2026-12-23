#pragma once

#include <cstdint>
#include "common/EnumValue.h"

// Keep numeric wire codes and symbolic names in one list.
#define TARI_MOTION_SOURCE_SELECTION_VALUES(X) \
    X(UNAVAILABLE, 0) \
    X(NORMAL, 1) \
    X(TEST, 2)

#define TARI_MOTION_SOURCE_SELECTION_ENUM(name, value) name = value,
enum class MotionSourceSelection : uint8_t
{
    TARI_MOTION_SOURCE_SELECTION_VALUES(TARI_MOTION_SOURCE_SELECTION_ENUM)
};
#undef TARI_MOTION_SOURCE_SELECTION_ENUM

#define TARI_MOTION_SOURCE_SELECTION_METADATA(name, value) \
    {static_cast<uint8_t>(MotionSourceSelection::name), #name},
inline constexpr EnumValue<uint8_t> kMotionSourceSelectionValues[] = {
    TARI_MOTION_SOURCE_SELECTION_VALUES(TARI_MOTION_SOURCE_SELECTION_METADATA)
};
#undef TARI_MOTION_SOURCE_SELECTION_METADATA
#undef TARI_MOTION_SOURCE_SELECTION_VALUES
