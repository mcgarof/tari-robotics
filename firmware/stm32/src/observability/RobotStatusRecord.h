#pragma once

#include <cstdint>
#include "control/MotionSourceSelection.h"
#include "observability/RecordSchema.h"
#include "safety/RobotMode.h"
#include "safety/SafetyStatus.h"

// One completed control decision. Keep the inputs used by safety even if the
// estimator was reset or a new invalid torque was latched later in that cycle.
struct RobotStatusSnapshot
{
    uint32_t completedAtMs = 0;
    bool valid = false;
    uint8_t robotMode = static_cast<uint8_t>(RobotMode::BOOT);
    bool enableRequested = false;
    bool enableReleaseRequired = false;
    uint8_t imuHealth = static_cast<uint8_t>(HealthState::UNAVAILABLE);
    uint8_t motorHealth = static_cast<uint8_t>(HealthState::UNAVAILABLE);
    uint8_t wheelFeedbackHealth = static_cast<uint8_t>(HealthState::UNAVAILABLE);
    uint8_t controlHealth = static_cast<uint8_t>(HealthState::UNAVAILABLE);
    bool attitudeInitialized = false;
    bool tiltExceeded = false;
    bool invalidTorqueFault = false;
    bool driveEnableRequested = false;
    uint8_t physicalMotionSelection = static_cast<uint8_t>(MotionSourceSelection::UNAVAILABLE);
    bool commandFresh = false;
};

inline RobotStatusSnapshot captureRobotStatus(uint32_t completedAtMs, RobotMode mode,
    const SafetyStatus& safety, bool enableReleaseRequired, bool attitudeInitialized,
    bool invalidTorqueFault, bool driveEnableRequested, MotionSourceSelection physicalPosition,
    bool commandFresh)
{
    return {
        completedAtMs, true, static_cast<uint8_t>(mode),
        safety.enableRequested, enableReleaseRequired,
        static_cast<uint8_t>(safety.imu), static_cast<uint8_t>(safety.motorController),
        static_cast<uint8_t>(safety.wheelFeedback), static_cast<uint8_t>(safety.control),
        attitudeInitialized, safety.tiltExceeded, invalidTorqueFault, driveEnableRequested,
        static_cast<uint8_t>(physicalPosition), commandFresh
    };
}

// Used synchronously at dispatch. Only the serialized line survives during TX.
struct RobotStatusRecord
{
    uint32_t snapshotTimestampMs;
    uint32_t controlCycleAgeMs;
    std::reference_wrapper<const RobotStatusSnapshot> cycle;
};

namespace robot_status
{
template<typename Value>
constexpr auto cycleField(const char* name, Value RobotStatusSnapshot::* member)
{
    return record_schema::field(name, "-", &RobotStatusRecord::cycle, member);
}

constexpr auto healthField(const char* name, uint8_t RobotStatusSnapshot::* member)
{
    return record_schema::withEnumValues(cycleField(name, member), kHealthStateValues);
}
}

inline constexpr auto kRobotStatusSchema = record_schema::makeRecordSchema(
    "B", 1, "RobotStatus",
    record_schema::field("snapshot_timestamp_ms", "ms", &RobotStatusRecord::snapshotTimestampMs),
    robot_status::cycleField("control_cycle_valid", &RobotStatusSnapshot::valid),
    record_schema::field("control_cycle_age_ms", "ms", &RobotStatusRecord::controlCycleAgeMs),
    record_schema::withEnumValues(
        robot_status::cycleField("robot_mode", &RobotStatusSnapshot::robotMode), kRobotModeValues),
    robot_status::cycleField("enable_requested", &RobotStatusSnapshot::enableRequested),
    robot_status::cycleField("enable_release_required", &RobotStatusSnapshot::enableReleaseRequired),
    robot_status::healthField("imu_health", &RobotStatusSnapshot::imuHealth),
    robot_status::healthField("motor_health", &RobotStatusSnapshot::motorHealth),
    robot_status::healthField("wheel_feedback_health", &RobotStatusSnapshot::wheelFeedbackHealth),
    robot_status::healthField("control_health", &RobotStatusSnapshot::controlHealth),
    robot_status::cycleField("attitude_initialized", &RobotStatusSnapshot::attitudeInitialized),
    robot_status::cycleField("tilt_exceeded", &RobotStatusSnapshot::tiltExceeded),
    robot_status::cycleField("invalid_torque_fault", &RobotStatusSnapshot::invalidTorqueFault),
    robot_status::cycleField("drive_enable_requested", &RobotStatusSnapshot::driveEnableRequested),
    record_schema::withEnumValues(
        robot_status::cycleField("physical_motion_selection", &RobotStatusSnapshot::physicalMotionSelection),
        kMotionSourceSelectionValues),
    robot_status::cycleField("command_fresh", &RobotStatusSnapshot::commandFresh));

static_assert(record_schema::validSchema(kRobotStatusSchema), "Invalid robot status schema");

inline std::size_t serializeRobotStatus(const RobotStatusSnapshot& cycle, uint32_t nowMs,
    char* buffer, std::size_t capacity)
{
    const RobotStatusRecord record{
        nowMs, cycle.valid ? static_cast<uint32_t>(nowMs - cycle.completedAtMs) : 0u,
        std::cref(cycle)};
    return record_schema::serializeRecord(kRobotStatusSchema, record, buffer, capacity);
}
