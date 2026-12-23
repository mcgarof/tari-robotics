#pragma once

#include <cmath>
#include <cstdint>
#include "motor/OdescMotorController.h"
#include "observability/RobotStatusRecord.h"

#define TARI_MOTOR_SIDES(X) \
    X(LEFT, 0) \
    X(RIGHT, 1)

#define TARI_MOTOR_SIDE_ENUM(name, value) name = value,
enum class MotorSide : uint8_t
{
    TARI_MOTOR_SIDES(TARI_MOTOR_SIDE_ENUM)
};
#undef TARI_MOTOR_SIDE_ENUM

#define TARI_MOTOR_SIDE_METADATA(name, value) {static_cast<uint8_t>(MotorSide::name), #name},
inline constexpr EnumValue<uint8_t> kMotorSideValues[] = {
    TARI_MOTOR_SIDES(TARI_MOTOR_SIDE_METADATA)
};
#undef TARI_MOTOR_SIDE_METADATA
#undef TARI_MOTOR_SIDES

struct MotorDriveStatus
{
    uint32_t snapshotTimestampMs;
    bool applyValid;
    uint32_t applyAgeMs;
    bool driveEnableRequested;
    bool closedLoopConfirmed;
    bool torqueClamped;
    bool invalidTorque;
    int32_t driverTorqueLimit;
    bool busVoltageReceived;
    uint32_t busVoltageAgeMs;
    bool busVoltageFresh;
    int32_t busVoltage;
};

struct MotorAxisStatus
{
    uint32_t snapshotTimestampMs;
    uint8_t side;
    uint8_t nodeId;
    uint8_t axisHealth;
    bool heartbeatReceived;
    uint32_t heartbeatAgeMs;
    bool heartbeatFresh;
    uint8_t axisState;
    uint32_t axisError;
    uint8_t lastRequestedState;
    uint8_t stateRequestTx;
    uint32_t stateRequestAgeMs;
    int32_t lastRequestedTorque;
    uint8_t torqueRequestTx;
    uint32_t torqueRequestAgeMs;
    bool encoderReceived;
    uint32_t encoderAgeMs;
    bool encoderFresh;
    bool iqReceived;
    uint32_t iqAgeMs;
    bool iqFresh;
    int32_t iqSetpoint;
    int32_t iqMeasured;
};

struct MotorStatusSnapshot
{
    MotorDriveStatus drive;
    MotorAxisStatus left;
    MotorAxisStatus right;
};

namespace motor_status
{
constexpr int32_t kInvalid = INT32_MIN;

inline int32_t milliUnits(float value)
{
    // 2^31 is exactly representable in float, INT32_MAX is not.
    const float scaled = value * 1000.0f;
    if (!std::isfinite(scaled) || scaled <= -2147483648.0f || scaled >= 2147483648.0f)
        return kInvalid;
    return static_cast<int32_t>(std::round(scaled));
}

inline uint32_t age(uint32_t now, bool present, uint32_t then)
{
    return present ? static_cast<uint32_t>(now - then) : 0u;
}

// Diagnostic validity windows only. Do not feed them back into actuation.
constexpr uint32_t telemetryTimeout(OdescTelemetryRequest request)
{
    return 3u * OdescTelemetryScheduler::periodMs(request);
}

inline MotorAxisStatus captureAxis(uint32_t now, MotorSide side, uint8_t nodeId,
    const OdescAxisStatus& axis, const OdescAxisRequests& requests,
    OdescEncoderStatus encoder, uint32_t heartbeatTimeout, uint32_t encoderTimeout)
{
    const auto& iq = axis.iq;
    const auto iqRequest = side == MotorSide::LEFT
        ? OdescTelemetryRequest::LEFT_IQ : OdescTelemetryRequest::RIGHT_IQ;
    return {
        now, static_cast<uint8_t>(side), nodeId,
        static_cast<uint8_t>(getAxisHealth(axis, now, heartbeatTimeout)),
        axis.heartbeatReceived, age(now, axis.heartbeatReceived, axis.lastHeartbeatMs),
        isHeartbeatFresh(axis, now, heartbeatTimeout), axis.axisState, axis.axisError,
        static_cast<uint8_t>(requests.lastRequestedState), static_cast<uint8_t>(requests.stateTx),
        age(now, requests.stateTx != TxAttemptResult::NOT_ATTEMPTED, requests.stateAttemptMs),
        milliUnits(requests.lastRequestedTorqueNm), static_cast<uint8_t>(requests.torqueTx),
        age(now, requests.torqueTx != TxAttemptResult::NOT_ATTEMPTED, requests.torqueAttemptMs),
        encoder.received, age(now, encoder.received, encoder.lastUpdateMs),
        encoder.fresh(now, encoderTimeout),
        iq.received, age(now, iq.received, iq.lastUpdateMs),
        isIqStatusFresh(iq, now, telemetryTimeout(iqRequest)),
        milliUnits(iq.setpoint), milliUnits(iq.measured)
    };
}
}

// Called once at dispatch in the cooperative loop. No driver references escape.
inline MotorStatusSnapshot captureMotorStatus(uint32_t now, const OdescMotorController& driver,
    const RobotStatusSnapshot& cycle, uint32_t encoderTimeout)
{
    const auto& status = driver.status();
    const auto& power = status.power;
    const auto& apply = driver.lastApplyResult();
    const auto heartbeatTimeout = driver.heartbeatTimeoutMs();
    return {
        {now, cycle.valid, motor_status::age(now, cycle.valid, cycle.completedAtMs),
            cycle.driveEnableRequested, driver.closedLoopActive(now, heartbeatTimeout),
            apply.torqueClamped, apply.invalidTorque,
            motor_status::milliUnits(driver.driverTorqueLimitNm()),
            power.received, motor_status::age(now, power.received, power.lastUpdateMs),
            isPowerStatusFresh(power, now,
                motor_status::telemetryTimeout(OdescTelemetryRequest::BUS_VOLTAGE)),
            motor_status::milliUnits(power.busVoltage)},
        motor_status::captureAxis(now, MotorSide::LEFT, driver.leftNodeId(), status.left,
            driver.leftRequests(), driver.leftEncoderStatus(), heartbeatTimeout, encoderTimeout),
        motor_status::captureAxis(now, MotorSide::RIGHT, driver.rightNodeId(), status.right,
            driver.rightRequests(), driver.rightEncoderStatus(), heartbeatTimeout, encoderTimeout)
    };
}
