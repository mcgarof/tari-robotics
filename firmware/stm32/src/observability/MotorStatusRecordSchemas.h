#pragma once

#include "motor/OdescCanProtocol.h"
#include "observability/MotorStatusSnapshot.h"
#include "observability/RecordSchema.h"

namespace motor_status
{
inline constexpr EnumValue<int32_t> kInvalidValues[] = {{kInvalid, "INVALID"}};

template<typename Record>
constexpr auto scaledField(const char* name, const char* unit, int32_t Record::* member)
{
    return record_schema::withEnumValues(record_schema::field(name, unit, member), kInvalidValues);
}
}

inline constexpr auto kMotorDriveStatusSchema = record_schema::makeRecordSchema(
    "D", 1, "MotorDriveStatus",
    record_schema::field("snapshot_timestamp_ms", "ms", &MotorDriveStatus::snapshotTimestampMs),
    record_schema::field("apply_valid", "-", &MotorDriveStatus::applyValid),
    record_schema::field("apply_age_ms", "ms", &MotorDriveStatus::applyAgeMs),
    record_schema::field("drive_enable_requested", "-", &MotorDriveStatus::driveEnableRequested),
    record_schema::field("closed_loop_confirmed", "-", &MotorDriveStatus::closedLoopConfirmed),
    record_schema::field("torque_clamped", "-", &MotorDriveStatus::torqueClamped),
    record_schema::field("invalid_torque", "-", &MotorDriveStatus::invalidTorque),
    motor_status::scaledField("driver_torque_limit", "mNm", &MotorDriveStatus::driverTorqueLimit),
    record_schema::field("bus_voltage_received", "-", &MotorDriveStatus::busVoltageReceived),
    record_schema::field("bus_voltage_age_ms", "ms", &MotorDriveStatus::busVoltageAgeMs),
    record_schema::field("bus_voltage_fresh", "-", &MotorDriveStatus::busVoltageFresh),
    motor_status::scaledField("bus_voltage", "mV", &MotorDriveStatus::busVoltage));

static_assert(record_schema::validSchema(kMotorDriveStatusSchema), "Invalid MotorDriveStatus schema");

inline constexpr auto kMotorAxisStatusSchema = record_schema::makeRecordSchema(
    "A", 1, "MotorAxisStatus",
    record_schema::field("snapshot_timestamp_ms", "ms", &MotorAxisStatus::snapshotTimestampMs),
    record_schema::withEnumValues(
        record_schema::field("side", "-", &MotorAxisStatus::side),
        kMotorSideValues),
    record_schema::field("node_id", "-", &MotorAxisStatus::nodeId),
    record_schema::withEnumValues(
        record_schema::field("axis_health", "-", &MotorAxisStatus::axisHealth),
        kHealthStateValues),
    record_schema::field("heartbeat_received", "-", &MotorAxisStatus::heartbeatReceived),
    record_schema::field("heartbeat_age_ms", "ms", &MotorAxisStatus::heartbeatAgeMs),
    record_schema::field("heartbeat_fresh", "-", &MotorAxisStatus::heartbeatFresh),
    record_schema::withEnumValues(
        record_schema::field("axis_state", "-", &MotorAxisStatus::axisState),
        OdescCanProtocol::kAxisStateValues),
    record_schema::field("axis_error", "-", &MotorAxisStatus::axisError),
    record_schema::withEnumValues(
        record_schema::field("last_requested_state", "-", &MotorAxisStatus::lastRequestedState),
        OdescCanProtocol::kAxisStateValues),
    record_schema::withEnumValues(
        record_schema::field("state_request_tx", "-", &MotorAxisStatus::stateRequestTx),
        kTxAttemptResultValues),
    record_schema::field("state_request_age_ms", "ms", &MotorAxisStatus::stateRequestAgeMs),
    motor_status::scaledField("last_requested_torque", "mNm", &MotorAxisStatus::lastRequestedTorque),
    record_schema::withEnumValues(
        record_schema::field("torque_request_tx", "-", &MotorAxisStatus::torqueRequestTx),
        kTxAttemptResultValues),
    record_schema::field("torque_request_age_ms", "ms", &MotorAxisStatus::torqueRequestAgeMs),
    record_schema::field("encoder_received", "-", &MotorAxisStatus::encoderReceived),
    record_schema::field("encoder_age_ms", "ms", &MotorAxisStatus::encoderAgeMs),
    record_schema::field("encoder_fresh", "-", &MotorAxisStatus::encoderFresh),
    record_schema::field("iq_received", "-", &MotorAxisStatus::iqReceived),
    record_schema::field("iq_age_ms", "ms", &MotorAxisStatus::iqAgeMs),
    record_schema::field("iq_fresh", "-", &MotorAxisStatus::iqFresh),
    motor_status::scaledField("iq_setpoint", "mA", &MotorAxisStatus::iqSetpoint),
    motor_status::scaledField("iq_measured", "mA", &MotorAxisStatus::iqMeasured));

static_assert(record_schema::validSchema(kMotorAxisStatusSchema), "Invalid MotorAxisStatus schema");
