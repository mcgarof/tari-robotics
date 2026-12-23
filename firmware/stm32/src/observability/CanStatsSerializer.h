#pragma once

#include <cstddef>
#include <functional>

#include "observability/CanStatsRecordSchemas.h"

inline std::size_t serializeCanDriverStats(
    const CanStatsSnapshot& snapshot,
    char* buffer,
    std::size_t bufferSize)
{
    return record_schema::serializeRecord(
        kCanDriverSchema, snapshot, buffer, bufferSize);
}

inline std::size_t serializeCanControllerStatus(
    const CanStatsSnapshot& snapshot,
    char* buffer,
    std::size_t bufferSize)
{
    return record_schema::serializeRecord(
        kCanControllerSchema, snapshot, buffer, bufferSize);
}

inline std::size_t serializeCanRequestStats(
    const CanStatsSnapshot& snapshot,
    OdescTelemetryRequest request,
    char* buffer,
    std::size_t bufferSize)
{
    if (buffer == nullptr || bufferSize == 0)
        return 0;

    const auto index =
        static_cast<std::size_t>(request);

    if (index >= CanStatsSnapshot::kRequestCount)
        return 0;

    const CanRequestRecordView view{
        static_cast<uint8_t>(index),
        std::cref(snapshot.requests[index])
    };

    return record_schema::serializeRecord(
        kCanRequestSchema, view, buffer, bufferSize);
}
