#pragma once

#include <cstdint>

struct CanStats
{
    // TX statistics.
    uint32_t txQueuedCount = 0;
    uint32_t txQueueFullCount = 0;
    uint32_t txInvalidFrameCount = 0;
    uint32_t txEnqueueErrorCount = 0;

    // RX statistics.
    uint32_t rxFrameCount = 0;
    uint32_t rxRejectedFrameCount = 0;
    uint32_t rxReadErrorCount = 0;
    uint32_t rxFifoFullEvents = 0;
    uint32_t rxFifoLostEvents = 0;
    uint32_t rxFifoHighWatermark = 0;

    uint32_t lastRxId = 0;
};
