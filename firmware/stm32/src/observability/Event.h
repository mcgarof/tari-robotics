#pragma once

#include <cstdint>

#include "common/EnumValue.h"

// Keep wire codes stable and generate discovery names from the same lists.
#define TARI_EVENT_ID_VALUES(X) \
    X(CONTROL_OVERRUN, 0) \
    X(IMU_FAULT, 1) \
    X(TILT_EXCEEDED, 2) \
    X(COMMAND_TIMEOUT, 3) \
    X(MOTOR_HEARTBEAT_LOST, 4) \
    X(MOTOR_FAULT, 5) \
    X(SAFE_STOP_ENTERED, 6) \
    X(FAULT_ENTERED, 7) \
    X(PARAM_CHANGE, 8) \
    X(ENABLE_ON, 9) \
    X(ENABLE_OFF, 10) \
    X(SAFETY_RESET_PRESSED, 11) \
    X(MOTION_MODE_NORMAL, 12) \
    X(MOTION_MODE_TEST, 13)

#define TARI_EVENT_ID_ENUM(name, value) name = value,
enum class EventId : uint16_t {
    TARI_EVENT_ID_VALUES(TARI_EVENT_ID_ENUM)
};
#undef TARI_EVENT_ID_ENUM

#define TARI_EVENT_ID_METADATA(name, value) \
    {static_cast<uint16_t>(EventId::name), #name},
inline constexpr EnumValue<uint16_t> kEventIdValues[] = {
    TARI_EVENT_ID_VALUES(TARI_EVENT_ID_METADATA)
};
#undef TARI_EVENT_ID_METADATA
#undef TARI_EVENT_ID_VALUES

#define TARI_EVENT_SEVERITY_VALUES(X) \
    X(INFO, 0) \
    X(WARNING, 1) \
    X(ERROR, 2) \
    X(CRITICAL, 3)

#define TARI_EVENT_SEVERITY_ENUM(name, value) name = value,
enum class EventSeverity : uint8_t {
    TARI_EVENT_SEVERITY_VALUES(TARI_EVENT_SEVERITY_ENUM)
};
#undef TARI_EVENT_SEVERITY_ENUM

#define TARI_EVENT_SEVERITY_METADATA(name, value) \
    {static_cast<uint8_t>(EventSeverity::name), #name},
inline constexpr EnumValue<uint8_t> kEventSeverityValues[] = {
    TARI_EVENT_SEVERITY_VALUES(TARI_EVENT_SEVERITY_METADATA)
};
#undef TARI_EVENT_SEVERITY_METADATA
#undef TARI_EVENT_SEVERITY_VALUES

struct Event {
    uint32_t timestampUs;
    uint32_t sequence;
    EventId id;
    EventSeverity severity;
};
