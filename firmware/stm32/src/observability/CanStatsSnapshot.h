#pragma once

#include <cstddef>
#include <cstdint>

#include "can/CanStats.h"
#include "motor/OdescTelemetryScheduler.h"

struct CanControllerStatus
{
    uint8_t tec = 0;
    uint8_t rec = 0;
    uint8_t cel = 0;
    uint8_t lec = 0;
    uint8_t activity = 0;

    bool rxErrorPassive = false;
    bool errorPassive = false;
    bool warning = false;
    bool busOff = false;

    bool errorCountersValid = false;
    bool protocolStatusValid = false;
};

struct CanStatsSnapshot
{
    static constexpr std::size_t kRequestCount =
        static_cast<std::size_t>(
            OdescTelemetryRequest::COUNT);

    uint32_t timestampUs = 0;

    CanStats driver{};

    OdescTelemetryRequestStats requests[kRequestCount]{};

    CanControllerStatus controller{};
};
