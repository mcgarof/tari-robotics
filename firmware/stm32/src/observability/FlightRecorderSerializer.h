#pragma once

#include <cstddef>
#include <cstdio>

#include "observability/FlightRecordSchemas.h"
#include "observability/Event.h"

inline std::size_t serializeFastFlightSample(
    const FastFlightSample& sample,
    char* buffer,
    std::size_t bufferSize)
{
    return record_schema::serializeRecord(kFastFlightSchema, sample, buffer, bufferSize);
}

inline std::size_t serializeSlowFlightSample(
    const SlowFlightSample& sample,
    char* buffer,
    std::size_t bufferSize)
{
    return record_schema::serializeRecord(kSlowFlightSchema, sample, buffer, bufferSize);
}

inline std::size_t serializeEvent(
    const Event& event,
    char* buffer,
    std::size_t bufferSize)
{
    const EventRecord record{
        event.timestampUs, event.sequence,
        static_cast<uint16_t>(event.id), static_cast<uint8_t>(event.severity)};
    return record_schema::serializeRecord(kEventSchema, record, buffer, bufferSize);
}

inline std::size_t serializeEventsLost(
    uint32_t expectedSequence,
    uint32_t oldestAvailableSequence,
    char* buffer,
    std::size_t bufferSize)
{
    if (buffer == nullptr || bufferSize == 0)
        return 0;

    const int length = std::snprintf(
        buffer,
        bufferSize,
        "L,%u,%lu,%lu\n",
        kFlightFormatVersion,
        static_cast<unsigned long>(expectedSequence),
        static_cast<unsigned long>(oldestAvailableSequence));

    if (length < 0)
        return 0;

    const auto required =
        static_cast<std::size_t>(length);

    if (required >= bufferSize)
        return 0;

    return required;
}
