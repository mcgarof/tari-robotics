#pragma once

#include "CanBus.h"
#include "CanStats.h"

#include <stm32g4xx.h>
#include <stm32g4xx_hal.h>
#include <stm32g4xx_hal_fdcan.h>


class Stm32FdCanBus : public CanBus
{
public:
    Stm32FdCanBus();

    bool begin();

    bool send(const CanFrame& frame) override;
    bool receive(CanFrame& frame) override;
    uint32_t rxFrameCount() const { return stats_.rxFrameCount; }
    uint32_t lastRxId() const { return stats_.lastRxId; }
    const CanStats& stats() const { return stats_; }
    bool getErrorCounters(FDCAN_ErrorCountersTypeDef& counters);
    bool getProtocolStatus(FDCAN_ProtocolStatusTypeDef& status);

private:
    FDCAN_HandleTypeDef handle_{};
    CanStats stats_{};
    void updateRxFifoEvents();
};