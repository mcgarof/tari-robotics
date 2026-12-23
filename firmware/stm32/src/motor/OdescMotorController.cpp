#include "OdescMotorController.h"
#include "OdescCanProtocol.h"
#include "TorqueLimiter.h"
#include <cmath>

namespace
{
constexpr float kTwoPi =
    2.0f * 3.14159265358979323846f;

constexpr TxAttemptResult enqueueResult(bool queued)
{
    return queued ? TxAttemptResult::QUEUED : TxAttemptResult::ENQUEUE_FAILED;
}
}

OdescMotorController::OdescMotorController(
    CanBus& canBus,
    OdescAxisMapping leftAxis,
    OdescAxisMapping rightAxis,
    uint32_t heartbeatTimeoutMs)
    : canBus_(canBus),
      leftAxis_(leftAxis),
      rightAxis_(rightAxis),
      heartbeatTimeoutMs_(heartbeatTimeoutMs),
      telemetryScheduler_(canBus, leftAxis.nodeId, rightAxis.nodeId)
{
}

void updateIqStatus(
    OdescIqStatus& status,
    const OdescCanProtocol::Iq& iq,
    uint32_t nowMs)
{
    status.received = true;
    status.lastUpdateMs = nowMs;
    status.setpoint = iq.setpoint;
    status.measured = iq.measured;
}

void OdescMotorController::sendStateRequest(
    uint8_t nodeId, OdescAxisRequests& requests, uint32_t state)
{
    const auto frame = OdescCanProtocol::makeSetAxisRequestedStateFrame(nodeId, state);
    requests.stateTx = enqueueResult(canBus_.send(frame));
    requests.lastRequestedState = state;
    requests.stateAttemptMs = nowMs_;
}

void OdescMotorController::sendStateRequests(uint32_t state)
{
    sendStateRequest(leftAxis_.nodeId, leftRequests_, state);
    sendStateRequest(rightAxis_.nodeId, rightRequests_, state);
}

void OdescMotorController::sendTorqueRequests(float nativeLeftNm, float nativeRightNm)
{
    const auto left = OdescCanProtocol::makeSetInputTorqueFrame(leftAxis_.nodeId, nativeLeftNm);
    const auto right = OdescCanProtocol::makeSetInputTorqueFrame(rightAxis_.nodeId, nativeRightNm);

    const bool leftQueued = canBus_.send(left);
    const bool rightQueued = canBus_.send(right);

    leftRequests_.lastRequestedTorqueNm = nativeLeftNm;
    rightRequests_.lastRequestedTorqueNm = nativeRightNm;
    leftRequests_.torqueAttemptMs = rightRequests_.torqueAttemptMs = nowMs_;
    leftRequests_.torqueTx = enqueueResult(leftQueued);
    rightRequests_.torqueTx = enqueueResult(rightQueued);
}

// Return true while this axis still needs confirmation. Compare unsigned ages
// so an old or same-tick IDLE cannot acknowledge a new disarm across rollover.
bool OdescMotorController::reconcileIdle(uint8_t nodeId, const OdescAxisStatus& axis,
    OdescAxisRequests& requests, bool pending, bool firstAttempt)
{
    const uint32_t elapsed = nowMs_ - requests.stateAttemptMs;
    if (!firstAttempt && isHeartbeatFresh(axis, nowMs_, heartbeatTimeoutMs_) &&
        axis.axisState == OdescCanProtocol::kAxisStateIdle &&
        (!pending || nowMs_ - axis.lastHeartbeatMs < elapsed))
        return false;

    const uint32_t retryMs = requests.stateTx == TxAttemptResult::ENQUEUE_FAILED
        ? kIdleEnqueueRetryMs : kIdleConfirmationRetryMs;
    if (firstAttempt || !pending || elapsed >= retryMs)
        sendStateRequest(nodeId, requests, OdescCanProtocol::kAxisStateIdle);
    return true;
}

bool OdescMotorController::admitDrive(bool requested)
{
    if (requested && (drivePhase_ == DrivePhase::Driving || drivePhase_ == DrivePhase::Startup))
    {
        drivePhase_ = DrivePhase::Driving;
        return true;
    }

    if (drivePhase_ == DrivePhase::Driving)
    {
        // Split the two zero torques and two IDLE requests across control ticks.
        sendTorqueRequests(0.0f, 0.0f);
        closedLoopRequestSent_ = false;
        drivePhase_ = DrivePhase::ZeroSent;
        return false;
    }

    // Reject a premature request even if this tick supplies the final heartbeat.
    // Only a new disabled command releases the inhibit.
    const bool firstAttempt = drivePhase_ == DrivePhase::ZeroSent;
    enableBlocked_ = requested &&
        (enableBlocked_ || firstAttempt || leftIdlePending_ || rightIdlePending_);
    if (firstAttempt && nowMs_ == leftRequests_.torqueAttemptMs)
        return false;

    drivePhase_ = DrivePhase::Disabled;
    leftIdlePending_ = reconcileIdle(leftAxis_.nodeId, status_.left,
        leftRequests_, leftIdlePending_, firstAttempt);
    rightIdlePending_ = reconcileIdle(rightAxis_.nodeId, status_.right,
        rightRequests_, rightIdlePending_, firstAttempt);

    if (!requested)
        return false;
    if (leftIdlePending_ || rightIdlePending_ || enableBlocked_)
    {
        enableBlocked_ = true;
        return false;
    }

    drivePhase_ = DrivePhase::Driving;
    return true;
}

void OdescMotorController::apply(
    const ActuatorCommand& command)
{
    lastApplyResult_ = {};
    if (!admitDrive(command.driveEnabled))
        return;

    // Reject non-finite torque commands.
    if (!std::isfinite(command.leftTorque) ||
        !std::isfinite(command.rightTorque))
    {
        lastApplyResult_.invalidTorque = true;
        return;
    }

    const bool closedLoop =
        closedLoopActive(
            nowMs_,
            heartbeatTimeoutMs_);

    if (!closedLoop)
    {
        const bool closedLoopRequestDue =
            !closedLoopRequestSent_ ||
            static_cast<uint32_t>(
                nowMs_ - lastClosedLoopRequestMs_) >=
                kClosedLoopRetryMs;

        if (closedLoopRequestDue)
        {
            sendStateRequests(OdescCanProtocol::kAxisStateClosedLoopControl);

            lastClosedLoopRequestMs_ = nowMs_;
            closedLoopRequestSent_ = true;
        }

        sendTorqueRequests(0.0f, 0.0f);
        return;
    }

    // Apply the independent safety torque limit.
    const TorqueLimitResult limited = limitTorque(
        command.leftTorque,
        command.rightTorque,
        kSafetyMaxTorqueNm);

    lastApplyResult_.torqueClamped = limited.clamped;

    // Convert robot-coordinate torque to native axis coordinates.
    sendTorqueRequests(
        leftAxis_.convertSignedValue(limited.leftTorque),
        rightAxis_.convertSignedValue(limited.rightTorque));
}

void OdescMotorController::update(uint32_t nowMs)
{
    nowMs_ = nowMs;

    CanFrame frame{};

    while (canBus_.receive(frame))
    {
        OdescCanProtocol::Heartbeat heartbeat{};

        if (OdescCanProtocol::parseHeartbeat(
                frame,
                leftAxis_.nodeId,
                heartbeat))
        {
            status_.left.heartbeatReceived = true;
            status_.left.lastHeartbeatMs = nowMs;
            status_.left.axisError = heartbeat.axisError;
            status_.left.axisState = heartbeat.axisState;

            continue;
        }

        if (OdescCanProtocol::parseHeartbeat(
                frame,
                rightAxis_.nodeId,
                heartbeat))
        {
            status_.right.heartbeatReceived = true;
            status_.right.lastHeartbeatMs = nowMs;
            status_.right.axisError = heartbeat.axisError;
            status_.right.axisState = heartbeat.axisState;

            continue;
        }

        OdescCanProtocol::EncoderEstimates estimates{};

        if (OdescCanProtocol::parseEncoderEstimates(
                frame,
                leftAxis_.nodeId,
                estimates))
        {
            leftWheelSpeedRadS_ =
                leftAxis_.convertSignedValue(estimates.velocity) * kTwoPi;

            leftEncoderLastUpdateMs_ = nowMs;
            leftEncoderReceived_ = true;

            continue;
        }

        if (OdescCanProtocol::parseEncoderEstimates(
                frame,
                rightAxis_.nodeId,
                estimates))
        {
            rightWheelSpeedRadS_ =
                rightAxis_.convertSignedValue(estimates.velocity) * kTwoPi;

            rightEncoderLastUpdateMs_ = nowMs;
            rightEncoderReceived_ = true;

            continue;
        }

        OdescCanProtocol::Iq iq{};

        if (OdescCanProtocol::parseIq(
                frame,
                leftAxis_.nodeId,
                iq))
        {
            updateIqStatus(
                status_.left.iq,
                iq,
                nowMs);

            continue;
        }

        if (OdescCanProtocol::parseIq(
                frame,
                rightAxis_.nodeId,
                iq))
        {
            updateIqStatus(
                status_.right.iq,
                iq,
                nowMs);

            continue;
        }

        OdescCanProtocol::BusVoltage bus{};

        if (OdescCanProtocol::parseBusVoltage(
                frame,
                leftAxis_.nodeId,
                bus))
        {
            status_.power.received = true;
            status_.power.lastUpdateMs = nowMs;
            status_.power.busVoltage = bus.voltage;

            continue;
        }

        if (OdescCanProtocol::parseBusVoltage(
                frame,
                rightAxis_.nodeId,
                bus))
        {
            status_.power.received = true;
            status_.power.lastUpdateMs = nowMs;
            status_.power.busVoltage = bus.voltage;

            continue;
        }
    }
}

void OdescMotorController::updateTelemetry(uint32_t nowMs)
{
    telemetryScheduler_.update(nowMs);
}

const OdescTelemetryRequestStats&
OdescMotorController::telemetryStats(
    OdescTelemetryRequest request) const
{
    return telemetryScheduler_.stats(request);
}

const OdescMotorStatus& OdescMotorController::status() const
{
    return status_;
}

float OdescMotorController::leftWheelSpeedRadS() const
{
    return leftWheelSpeedRadS_;
}

float OdescMotorController::rightWheelSpeedRadS() const
{
    return rightWheelSpeedRadS_;
}

bool OdescMotorController::wheelSpeedsFresh(
    uint32_t nowMs,
    uint32_t timeoutMs) const
{
    return leftEncoderStatus().fresh(nowMs, timeoutMs) &&
        rightEncoderStatus().fresh(nowMs, timeoutMs);
}

bool OdescMotorController::closedLoopActive(
    uint32_t nowMs,
    uint32_t heartbeatTimeoutMs) const
{
    const bool leftHealthy =
        getAxisHealth(
            status_.left,
            nowMs,
            heartbeatTimeoutMs) == HealthState::OK;

    const bool rightHealthy =
        getAxisHealth(
            status_.right,
            nowMs,
            heartbeatTimeoutMs) == HealthState::OK;

    return
        leftHealthy &&
        rightHealthy &&
        status_.left.axisState ==
            OdescCanProtocol::kAxisStateClosedLoopControl &&
        status_.right.axisState ==
            OdescCanProtocol::kAxisStateClosedLoopControl;
}
