#pragma once

#include "observability/Event.h"
#include "observability/FastFlightSample.h"
#include "observability/SlowFlightSample.h"
#include "observability/RecordSchema.h"

constexpr unsigned kFlightFormatVersion = 1;

namespace flight_record_schema
{
// Scaled signed samples reserve INT16_MIN for non-finite source values.
// Advertise that reserved code using the existing symbolic metadata.
inline constexpr EnumValue<int16_t> kInvalidSampleValues[] = {
    {kInvalidFlightValue, "INVALID"}
};

template<typename Sample>
constexpr auto scaledField(const char* name, const char* unit, int16_t Sample::* member)
{
    return record_schema::withEnumValues(record_schema::field(name, unit, member),
        kInvalidSampleValues);
}
}

// These schemas describe encoded units, not the original floating-point units.
// Keep the existing F/S field order and encoding byte-for-byte.
inline constexpr auto kFastFlightSchema = record_schema::makeRecordSchema(
    "F", kFlightFormatVersion, "FastFlightSample",
    record_schema::field("timestamp_us", "us", &FastFlightSample::timestampUs),
    flight_record_schema::scaledField("pitch", kAngleEncodedUnit, &FastFlightSample::pitch),
    flight_record_schema::scaledField("pitch_rate", kAngularRateEncodedUnit, &FastFlightSample::pitchRate),
    flight_record_schema::scaledField("yaw", kAngleEncodedUnit, &FastFlightSample::yaw),
    flight_record_schema::scaledField("yaw_rate", kAngularRateEncodedUnit, &FastFlightSample::yawRate),
    flight_record_schema::scaledField("left_wheel_speed", kWheelSpeedEncodedUnit, &FastFlightSample::leftWheelSpeed),
    flight_record_schema::scaledField("right_wheel_speed", kWheelSpeedEncodedUnit, &FastFlightSample::rightWheelSpeed),
    flight_record_schema::scaledField("left_torque", kTorqueEncodedUnit, &FastFlightSample::leftTorque),
    flight_record_schema::scaledField("right_torque", kTorqueEncodedUnit, &FastFlightSample::rightTorque));

static_assert(record_schema::validSchema(kFastFlightSchema), "Invalid fast flight schema");

inline constexpr auto kSlowFlightSchema = record_schema::makeRecordSchema(
    "S", kFlightFormatVersion, "SlowFlightSample",
    record_schema::field("timestamp_us", "us", &SlowFlightSample::timestampUs),
    flight_record_schema::scaledField("pitch", kAngleEncodedUnit, &SlowFlightSample::pitch),
    flight_record_schema::scaledField("pitch_rate", kAngularRateEncodedUnit, &SlowFlightSample::pitchRate),
    flight_record_schema::scaledField("yaw", kAngleEncodedUnit, &SlowFlightSample::yaw),
    flight_record_schema::scaledField("yaw_rate", kAngularRateEncodedUnit, &SlowFlightSample::yawRate),
    flight_record_schema::scaledField("left_wheel_speed", kWheelSpeedEncodedUnit, &SlowFlightSample::leftWheelSpeed),
    flight_record_schema::scaledField("right_wheel_speed", kWheelSpeedEncodedUnit, &SlowFlightSample::rightWheelSpeed),
    flight_record_schema::scaledField("command_velocity", kVelocityEncodedUnit, &SlowFlightSample::commandVelocity),
    flight_record_schema::scaledField("command_steering", kAngularRateEncodedUnit, &SlowFlightSample::commandSteering),
    flight_record_schema::scaledField("speed_integral_torque", kTorqueEncodedUnit, &SlowFlightSample::speedIntegralTorque),
    record_schema::field("robot_mode", "-", &SlowFlightSample::robotMode),
    record_schema::field("status_flags", "-", &SlowFlightSample::statusFlags));

static_assert(record_schema::validSchema(kSlowFlightSchema), "Invalid slow flight schema");

// Only the wire representation uses integers for the two enum fields.
struct EventRecord
{
    uint32_t timestampUs;
    uint32_t sequence;
    uint16_t eventId;
    uint8_t severity;
};

inline constexpr auto kEventSchema = record_schema::makeRecordSchema(
    "E", kFlightFormatVersion, "Event",
    record_schema::field("timestamp_us", "us", &EventRecord::timestampUs),
    record_schema::field("sequence", "-", &EventRecord::sequence),
    record_schema::withEnumValues(
        record_schema::field("event_id", "-", &EventRecord::eventId), kEventIdValues),
    record_schema::withEnumValues(
        record_schema::field("severity", "-", &EventRecord::severity), kEventSeverityValues));

static_assert(record_schema::validSchema(kEventSchema), "Invalid event schema");
