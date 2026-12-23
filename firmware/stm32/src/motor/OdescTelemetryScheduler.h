#pragma once

#include <cstddef>
#include <cstdint>
#include "common/EnumValue.h"
#include "../can/CanBus.h"

struct OdescTelemetryRequestStats
{
    uint32_t requestsQueued = 0;
    uint32_t sendFailures = 0;
    uint32_t retryAttempts = 0;
    uint32_t retrySuccesses = 0;
    uint32_t droppedRequests = 0;
    uint32_t skippedSlots = 0;
};

// Keep protocol IDs and their symbolic names in one canonical list.
// The scheduler also uses these IDs as contiguous array indices.
#define TARI_ODESC_TELEMETRY_REQUESTS(X) \
    X(LEFT_ENCODER, 0) \
    X(RIGHT_ENCODER, 1) \
    X(LEFT_IQ, 2) \
    X(RIGHT_IQ, 3) \
    X(BUS_VOLTAGE, 4)

#define TARI_REQUEST_ENUM(name, value) name = value,
enum class OdescTelemetryRequest : uint8_t
{
    TARI_ODESC_TELEMETRY_REQUESTS(TARI_REQUEST_ENUM)
    COUNT
};
#undef TARI_REQUEST_ENUM

#define TARI_REQUEST_METADATA(name, value) \
    {static_cast<uint8_t>(OdescTelemetryRequest::name), #name},
inline constexpr EnumValue<uint8_t> kOdescTelemetryRequestValues[] = {
    TARI_ODESC_TELEMETRY_REQUESTS(TARI_REQUEST_METADATA)
};
#undef TARI_REQUEST_METADATA
#undef TARI_ODESC_TELEMETRY_REQUESTS

constexpr bool validOdescTelemetryRequestIndices()
{
    constexpr auto count = sizeof(kOdescTelemetryRequestValues) /
        sizeof(kOdescTelemetryRequestValues[0]);
    if (count != static_cast<std::size_t>(OdescTelemetryRequest::COUNT))
        return false;
    for (std::size_t i = 0; i < count; ++i)
        if (kOdescTelemetryRequestValues[i].value != i) return false;
    return true;
}
static_assert(validOdescTelemetryRequestIndices(), "Request IDs must be contiguous indices");

class OdescTelemetryScheduler
{
public:
    OdescTelemetryScheduler(
        CanBus& canBus,
        uint8_t leftNodeId,
        uint8_t rightNodeId);

    void update(uint32_t nowMs);

    static constexpr uint32_t periodMs(OdescTelemetryRequest request)
    {
        const auto index = static_cast<uint8_t>(request);
        return index < kRequestCount ? kRequestConfigs[index].periodMs : 0;
    }

    const OdescTelemetryRequestStats& stats(
        OdescTelemetryRequest request) const;

private:
    struct RequestConfig
    {
        uint32_t periodMs;
        uint32_t phaseMs;
        bool retryEnabled;
    };

    struct RequestState
    {
        uint32_t lastSlotMs = 0;
        uint32_t lastAttemptMs = 0;
        bool retryPending = false;

        OdescTelemetryRequestStats stats{};
    };

    static constexpr uint8_t kRequestCount =
        static_cast<uint8_t>(
            OdescTelemetryRequest::COUNT);

    static constexpr uint32_t kRetryDelayMs = 1;

    static constexpr RequestConfig
        kRequestConfigs[kRequestCount] = {
            {10,   0, true},  // Left encoder
            {10,   5, true},  // Right encoder
            {50,   2, false}, // Left Iq
            {50,  27, false}, // Right Iq
            {500,  8, false}  // Bus voltage
        };

    CanBus& canBus_;

    uint8_t leftNodeId_;
    uint8_t rightNodeId_;

    bool initialized_ = false;

    RequestState states_[kRequestCount]{};

    void initialize(uint32_t nowMs);

    CanFrame makeRequestFrame(
        OdescTelemetryRequest request) const;

    bool processNewSlot(
        uint8_t index,
        uint32_t nowMs);

    bool processRetry(
        uint8_t index,
        uint32_t nowMs);
};