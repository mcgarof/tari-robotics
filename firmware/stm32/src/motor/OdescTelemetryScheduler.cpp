#include "OdescTelemetryScheduler.h"
#include "OdescCanProtocol.h"

OdescTelemetryScheduler::OdescTelemetryScheduler(
    CanBus& canBus,
    uint8_t leftNodeId,
    uint8_t rightNodeId)
    : canBus_(canBus),
      leftNodeId_(leftNodeId),
      rightNodeId_(rightNodeId)
{
}

void OdescTelemetryScheduler::initialize(uint32_t nowMs)
{
    for (uint8_t i = 0; i < kRequestCount; ++i)
    {
        const RequestConfig& config = kRequestConfigs[i];

        states_[i].lastSlotMs =
            nowMs + config.phaseMs - config.periodMs;
    }

    initialized_ = true;
}

CanFrame OdescTelemetryScheduler::makeRequestFrame(
    OdescTelemetryRequest request) const
{
    switch (request)
    {
        case OdescTelemetryRequest::LEFT_ENCODER:
            return OdescCanProtocol::
                makeGetEncoderEstimatesFrame(leftNodeId_);

        case OdescTelemetryRequest::RIGHT_ENCODER:
            return OdescCanProtocol::
                makeGetEncoderEstimatesFrame(rightNodeId_);

        case OdescTelemetryRequest::LEFT_IQ:
            return OdescCanProtocol::
                makeGetIqFrame(leftNodeId_);

        case OdescTelemetryRequest::RIGHT_IQ:
            return OdescCanProtocol::
                makeGetIqFrame(rightNodeId_);

        case OdescTelemetryRequest::BUS_VOLTAGE:
            return OdescCanProtocol::
                makeGetBusVoltageFrame(leftNodeId_);

        default:
            return CanFrame{};
    }
}

bool OdescTelemetryScheduler::processNewSlot(
    uint8_t index,
    uint32_t nowMs)
{
    const RequestConfig& config =
        kRequestConfigs[index];

    RequestState& state = states_[index];

    const uint32_t elapsedMs =
        nowMs - state.lastSlotMs;

    if (elapsedMs < config.periodMs)
    {
        return false;
    }

    const uint32_t elapsedSlots =
        elapsedMs / config.periodMs;

    state.lastSlotMs +=
        elapsedSlots * config.periodMs;

    state.stats.skippedSlots +=
        elapsedSlots - 1u;

    // Cancel any retry belonging to a previous slot.
    if (state.retryPending)
    {
        state.retryPending = false;
        ++state.stats.droppedRequests;
    }

    const CanFrame frame = makeRequestFrame(
        static_cast<OdescTelemetryRequest>(index));

    state.lastAttemptMs = nowMs;

    if (canBus_.send(frame))
    {
        ++state.stats.requestsQueued;
    }
    else
    {
        ++state.stats.sendFailures;

        if (config.retryEnabled)
        {
            state.retryPending = true;
        }
        else
        {
            ++state.stats.droppedRequests;
        }
    }

    return true;
}

bool OdescTelemetryScheduler::processRetry(
    uint8_t index,
    uint32_t nowMs)
{
    RequestState& state = states_[index];

    if (!state.retryPending)
    {
        return false;
    }

    if ((nowMs - state.lastAttemptMs) < kRetryDelayMs)
    {
        return false;
    }

    // Only one retry is allowed per slot.
    state.retryPending = false;
    state.lastAttemptMs = nowMs;

    ++state.stats.retryAttempts;

    const CanFrame frame = makeRequestFrame(
        static_cast<OdescTelemetryRequest>(index));

    if (canBus_.send(frame))
    {
        ++state.stats.requestsQueued;
        ++state.stats.retrySuccesses;
    }
    else
    {
        ++state.stats.sendFailures;
        ++state.stats.droppedRequests;
    }

    return true;
}

void OdescTelemetryScheduler::update(uint32_t nowMs)
{
    if (!initialized_)
    {
        initialize(nowMs);
    }

    constexpr uint8_t kFirstDiagnosticRequest =
        static_cast<uint8_t>(
            OdescTelemetryRequest::LEFT_IQ);

    // Priority 1: new encoder requests.
    for (uint8_t i = 0; i < kFirstDiagnosticRequest; ++i)
    {
        if (processNewSlot(i, nowMs))
        {
            return;
        }
    }

    // Priority 2: pending encoder retries.
    for (uint8_t i = 0; i < kFirstDiagnosticRequest; ++i)
    {
        if (processRetry(i, nowMs))
        {
            return;
        }
    }

    // Priority 3: diagnostic requests.
    for (uint8_t i = kFirstDiagnosticRequest;
         i < kRequestCount;
         ++i)
    {
        if (processNewSlot(i, nowMs))
        {
            return;
        }
    }
}

const OdescTelemetryRequestStats&
OdescTelemetryScheduler::stats(
    OdescTelemetryRequest request) const
{
    const uint8_t index =
        static_cast<uint8_t>(request);

    if (index >= kRequestCount)
    {
        static constexpr OdescTelemetryRequestStats
            emptyStats{};

        return emptyStats;
    }

    return states_[index].stats;
}
