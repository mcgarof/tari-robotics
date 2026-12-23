#pragma once

#include <tuple>
#include "observability/CanStatsRecordSchemas.h"
#include "observability/FlightRecordSchemas.h"
#include "observability/FlightRecorderStatus.h"
#include "observability/MotionTestStatusRecord.h"
#include "observability/RobotStatusRecord.h"
#include "observability/MotorStatusRecordSchemas.h"

// The registry holds references to canonical schemas, not copies of fields.
// Only records with migrated schemas are advertised.
inline constexpr auto kRecordSchemaRegistry = std::tie(
    kCanDriverSchema, kCanControllerSchema, kCanRequestSchema,
    kFastFlightSchema, kSlowFlightSchema, kFlightRecorderStatusSchema,
    kMotionTestStatusSchema, kEventSchema, kRobotStatusSchema,
    kMotorDriveStatusSchema, kMotorAxisStatusSchema);

namespace record_schema_discovery
{
template<typename Schema>
constexpr std::size_t recordCount(const Schema& schema)
{
    return 1 + Schema::fieldCount + std::apply([](const auto&... f) {
        return (std::size_t{0} + ... + std::decay_t<decltype(f)>::enumValueCount);
    }, schema.fields);
}

template<typename Schema>
std::size_t serializeAt(const Schema& schema, std::size_t index,
    char* buffer, std::size_t capacity)
{
    if (index == 0)
        return record_schema::serializeSchemaHeader(schema, buffer, capacity);
    --index;

    for (std::size_t field = 0; field < Schema::fieldCount; ++field)
    {
        if (index == 0)
            return record_schema::serializeSchemaField(schema, field, buffer, capacity);
        --index;

        const auto count = record_schema::schemaEnumValueCount(schema, field);
        if (index < count)
            return record_schema::serializeSchemaEnumValue(
                schema, field, index, buffer, capacity);
        index -= count;
    }
    return 0;
}
}

inline constexpr std::size_t kRecordSchemaDiscoveryCount =
    std::apply([](const auto&... schema) {
        return (std::size_t{0} + ... + record_schema_discovery::recordCount(schema));
    }, kRecordSchemaRegistry);

// Flatten the heterogeneous registry into a logical stream of metadata lines.
// No flattened table or extra output buffer is allocated.
inline std::size_t serializeRecordSchemaDiscoveryAt(std::size_t index,
    char* buffer, std::size_t capacity)
{
    if (!buffer || !capacity) return 0;
    buffer[0] = '\0';
    if (index >= kRecordSchemaDiscoveryCount) return 0;
    std::size_t length = 0;
    const auto visit = [&](const auto& schema) {
        const auto count = record_schema_discovery::recordCount(schema);
        if (index >= count)
        {
            index -= count;
            return false;
        }
        length = record_schema_discovery::serializeAt(schema, index, buffer, capacity);
        return true;
    };
    std::apply([&](const auto&... schema) { return (visit(schema) || ...); },
        kRecordSchemaRegistry);
    return length;
}
