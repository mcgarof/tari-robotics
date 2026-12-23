#pragma once

#include "MotorController.h"
#include "../can/CanBus.h"
#include "OdescMotorStatus.h"
#include "OdescTelemetryScheduler.h"
#include "common/EnumValue.h"

// Positive wheel motion always means forward in robot coordinates.
enum class OdescAxisDirection : uint8_t
{
    Normal,
    Inverted
};

struct OdescAxisMapping
{
    uint8_t nodeId;
    OdescAxisDirection direction;

    constexpr OdescAxisMapping(
        uint8_t nodeId,
        OdescAxisDirection direction)
        : nodeId(nodeId), direction(direction)
    {
    }

    // The same sign conversion applies in both directions.
    constexpr float convertSignedValue(float value) const
    {
        if (value == 0.0f)
        {
            return 0.0f;
        }

        return direction == OdescAxisDirection::Inverted
            ? -value
            : value;
    }
};

// Local CAN enqueue result only. QUEUED does not imply receipt by the axis.
#define TARI_TX_ATTEMPT_RESULTS(X) \
    X(NOT_ATTEMPTED, 0) \
    X(QUEUED, 1) \
    X(ENQUEUE_FAILED, 2)

#define TARI_TX_ATTEMPT_ENUM(name, value) name = value,
enum class TxAttemptResult : uint8_t
{
    TARI_TX_ATTEMPT_RESULTS(TARI_TX_ATTEMPT_ENUM)
};
#undef TARI_TX_ATTEMPT_ENUM

#define TARI_TX_ATTEMPT_METADATA(name, value) \
    {static_cast<uint8_t>(TxAttemptResult::name), #name},
inline constexpr EnumValue<uint8_t> kTxAttemptResultValues[] = {
    TARI_TX_ATTEMPT_RESULTS(TARI_TX_ATTEMPT_METADATA)
};
#undef TARI_TX_ATTEMPT_METADATA
#undef TARI_TX_ATTEMPT_RESULTS

// Independent histories. Times refer to the driver's update(nowMs) time base.
// Values and times are meaningful only after the corresponding first attempt.
struct OdescAxisRequests
{
    uint32_t lastRequestedState = 0;
    uint32_t stateAttemptMs = 0;
    float lastRequestedTorqueNm = 0.0f; // Native ODESC axis coordinates.
    uint32_t torqueAttemptMs = 0;
    TxAttemptResult stateTx = TxAttemptResult::NOT_ATTEMPTED;
    TxAttemptResult torqueTx = TxAttemptResult::NOT_ATTEMPTED;
};

struct ActuatorApplyResult
{
    bool torqueClamped = false;
    bool invalidTorque = false;
};

class OdescMotorController : public MotorController
{
public:
    OdescMotorController(
        CanBus& canBus,
        OdescAxisMapping leftAxis,
        OdescAxisMapping rightAxis,
        uint32_t heartbeatTimeoutMs);

    void apply(const ActuatorCommand& command) override;

    void update(uint32_t nowMs);

    void updateTelemetry(uint32_t nowMs);

    const OdescTelemetryRequestStats& telemetryStats(
        OdescTelemetryRequest request) const;

    const OdescMotorStatus& status() const;

    uint8_t leftNodeId() const { return leftAxis_.nodeId; }
    uint8_t rightNodeId() const { return rightAxis_.nodeId; }
    uint32_t heartbeatTimeoutMs() const { return heartbeatTimeoutMs_; }
    static constexpr float driverTorqueLimitNm() { return kSafetyMaxTorqueNm; }

    OdescEncoderStatus leftEncoderStatus() const
    {
        return {leftEncoderReceived_, leftEncoderLastUpdateMs_};
    }

    OdescEncoderStatus rightEncoderStatus() const
    {
        return {rightEncoderReceived_, rightEncoderLastUpdateMs_};
    }

    float leftWheelSpeedRadS() const;
    float rightWheelSpeedRadS() const;

    bool wheelSpeedsFresh(
        uint32_t nowMs,
        uint32_t timeoutMs) const;
    
    bool closedLoopActive(
        uint32_t nowMs,
        uint32_t heartbeatTimeoutMs) const;

    const ActuatorApplyResult& lastApplyResult() const
    {
        return lastApplyResult_;
    }

    const OdescAxisRequests& leftRequests() const { return leftRequests_; }
    const OdescAxisRequests& rightRequests() const { return rightRequests_; }

private:
    void sendStateRequest(uint8_t nodeId, OdescAxisRequests& requests, uint32_t state);
    void sendStateRequests(uint32_t state);
    bool reconcileIdle(uint8_t nodeId, const OdescAxisStatus& axis,
        OdescAxisRequests& requests, bool pending, bool firstAttempt);
    bool admitDrive(bool requested);
    void sendTorqueRequests(float nativeLeftNm, float nativeRightNm);

    CanBus& canBus_;

    const OdescAxisMapping leftAxis_;
    const OdescAxisMapping rightAxis_;

    uint32_t nowMs_ = 0;
    uint32_t heartbeatTimeoutMs_;
    OdescTelemetryScheduler telemetryScheduler_;
    uint32_t lastClosedLoopRequestMs_ = 0;
    bool closedLoopRequestSent_ = false;

    enum class DrivePhase : uint8_t { Startup, Driving, ZeroSent, Disabled };
    DrivePhase drivePhase_ = DrivePhase::Startup;
    bool leftIdlePending_ = false;
    bool rightIdlePending_ = false;
    bool enableBlocked_ = false;

    static constexpr uint32_t kIdleEnqueueRetryMs = 10;
    static constexpr uint32_t kIdleConfirmationRetryMs = 100;
    static constexpr uint32_t kClosedLoopRetryMs = 100; // initial TBV
    static constexpr float kSafetyMaxTorqueNm = 5.0f; // initial TBV

    OdescMotorStatus status_{};

    float leftWheelSpeedRadS_ = 0.0f;
    float rightWheelSpeedRadS_ = 0.0f;

    uint32_t leftEncoderLastUpdateMs_ = 0;
    uint32_t rightEncoderLastUpdateMs_ = 0;

    bool leftEncoderReceived_ = false;
    bool rightEncoderReceived_ = false;
    
    ActuatorApplyResult lastApplyResult_{};
    OdescAxisRequests leftRequests_{};
    OdescAxisRequests rightRequests_{};
};
