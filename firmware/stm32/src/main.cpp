#include <Arduino.h>
#include <cstdio>
#include <cstring>

#include "can/Stm32FdCanBus.h"
#include "motor/OdescMotorController.h"
#include "control/RobotController.h"
#include "safety/SafetyStatus.h"
#include "control/ControlWatchdog.h"
#include "control/MotionCommandArbiter.h"
#include "control/MotionModeSelector.h"
#include "control/MotionTestStartHandoff.h"
#include "control/AttitudeEstimator.h"
#include "imu/Lsm6dsv16xImu.h"
#include "control/MotionCommandReceiver.h"
#include "safety/TiltMonitor.h"
#include "safety/SafetyInputs.h"
#include "observability/Event.h"
#include "observability/EventRecorder.h"
#include "observability/PhysicalInputEvents.h"
#include "observability/FlightRecorder.h"
#include "observability/FlightRecorderStatus.h"
#include "observability/MotionTestStatusRecord.h"
#include "observability/RobotStatusRecord.h"
#include "observability/MotionTestCommandResult.h"
#include "observability/MotionTestFlightCapture.h"
#include "observability/FastFlightSample.h"
#include "observability/SlowFlightSample.h"
#include "observability/SampleDecimator.h"
#include "observability/ObservabilityDump.h"
#include "observability/FlightDumpPublisher.h"
#include "observability/FlightRecorderSerializer.h"
#include "observability/DebugSerialCoordinator.h"
#include "observability/DebugTransaction.h"
#include "observability/EventDumpPublisher.h"
#include "observability/LiveEventPublisher.h"
#include "control/ControlParameterRegistry.h"
#include "control/ControlParamsSerializer.h"
#include "observability/NonBlockingWriter.h"
#include "observability/CanStatsSnapshot.h"
#include "observability/CanStatsSerializer.h"
#include "observability/CanStatsPublisher.h"
#include "observability/MotorStatusPublisher.h"
#include "observability/CommandDiscoveryPublisher.h"
#include "observability/ParameterDiscoveryPublisher.h"
#include "observability/RecordSchemaDiscoveryPublisher.h"
#include "observability/FirmwareInfoSerializer.h"

namespace
{
constexpr float kPi = 3.14159265358979323846f;
constexpr uint32_t kMotorHeartbeatTimeoutMs = 200;
// Physical mounting verified during motor bring-up (MB.2.7b).
constexpr OdescAxisMapping kLeftMotorAxis{
    0, OdescAxisDirection::Inverted};
constexpr OdescAxisMapping kRightMotorAxis{
    1, OdescAxisDirection::Normal};
constexpr ControlParams kControlParams = defaultControlParams();

constexpr uint32_t kControlPeriodUs = 1000;
constexpr uint32_t kControlOverrunUs = 2000;
constexpr uint32_t kControlLostUs = 10000;
constexpr uint32_t kMaxConsecutiveControlOverruns = 3;

constexpr uint8_t kImuChipSelectPin = PB6;

constexpr uint32_t kWheelFeedbackTimeoutMs = 30;

constexpr uint32_t kCommandTimeoutMs = 200;

constexpr uint32_t kCommandBaudRate = 115200;
constexpr uint32_t kDebugBaudRate = 115200;

constexpr float kMaxCommandVelocity = 2.0f;       // m/s, valore iniziale TBV
constexpr float kMaxCommandSteeringRate = 1.5f;  // rad/s, valore iniziale TBV
constexpr MotionCommandLimits kMotionCommandLimits{
    kMaxCommandVelocity, kMaxCommandSteeringRate};

// Local experiments remain disabled until the physical selector and
// commissioning limits have been configured and validated.
constexpr uint32_t kMaxLocalTestDurationMs = 0;

constexpr float degreesToRadians(float degrees)
{
    return degrees * kPi / 180.0f;
}

constexpr float kTiltTripThresholdRad = degreesToRadians(40.0f); // TBV
constexpr float kTiltRecoveryThresholdRad = degreesToRadians(30.0f); // TBV

constexpr uint8_t kEnablePin = PB4;
constexpr uint8_t kSafetyResetPin = PB5;
constexpr uint8_t kTestSelectPin = PB3;

constexpr std::size_t kEventRecorderCapacity = 64;

constexpr uint8_t kSlowFlightDecimation = 5;

constexpr std::size_t kDebugResponseBufferSize = 256;

char debugResponseBuffer[kDebugResponseBufferSize]{};
NonBlockingWriter debugResponseWriter;

CanStatsPublisher canStatsPublisher;
MotorStatusPublisher motorStatusPublisher;
CommandDiscoveryPublisher commandDiscoveryPublisher;
ParameterDiscoveryPublisher parameterDiscoveryPublisher;
RecordSchemaDiscoveryPublisher recordSchemaDiscoveryPublisher;
bool canBusInitialized = false;

SampleDecimator slowFlightDecimator{kSlowFlightDecimation};

EventRecorder<kEventRecorderCapacity> eventRecorder;

EventDumpPublisher<kEventRecorderCapacity>eventDumpPublisher{serializeEvent};
LiveEventPublisher<kEventRecorderCapacity> liveEventPublisher;

FlightRecorder<FastFlightSample, kFastFlightRecorderCapacity> fastFlightRecorder;
FlightRecorder<SlowFlightSample, kSlowFlightRecorderCapacity> slowFlightRecorder;

ObservabilityDump observabilityDump;

FlightDumpPublisher<
    FastFlightSample,
    kFastFlightRecorderCapacity>
    fastFlightDumpPublisher{
        serializeFastFlightSample};

FlightDumpPublisher<
    SlowFlightSample,
    kSlowFlightRecorderCapacity>
    slowFlightDumpPublisher{
        serializeSlowFlightSample};

DebugSerialCoordinator debugSerialCoordinator;
DebugTransaction debugTransaction;

SafetyInputs safetyInputs;
PhysicalInputEvents physicalInputEvents;
RobotStatusSnapshot lastRobotCycle;
MotionModeSelector motionModeSelector;

Stm32FdCanBus canBus;

OdescMotorController motorController(
    canBus,
    kLeftMotorAxis,
    kRightMotorAxis,
    kMotorHeartbeatTimeoutMs);

RobotController robotController(kControlParams);

uint32_t lastControlUs = 0;

ControlWatchdog controlWatchdog(
    kControlOverrunUs,
    kControlLostUs,
    kMaxConsecutiveControlOverruns);

MotionCommandArbiter motionCommandArbiter(
    kMotionCommandLimits, kCommandTimeoutMs, kMaxLocalTestDurationMs);
MotionTestStartHandoff motionTestStartHandoff(kControlLostUs / 1000u);
MotionTestFlightCapture motionTestFlightCapture;
MotionCommandOwner lastMotionCommandOwner = MotionCommandOwner::NONE;

Lsm6dsv16xImu imu(kImuChipSelectPin);
AttitudeEstimator attitudeEstimator(0.5f);
AttitudeState attitude{};

RobotMode previousRobotMode = RobotMode::BOOT;

bool invalidTorqueFault = false;
bool previousPhysicalTiltExceeded = false;
bool previousCommandTimedOut = false;
HealthState previousImuHealth = HealthState::UNAVAILABLE;
HealthState previousMotorHealth = HealthState::UNAVAILABLE;
bool motorWasAvailable = false;

Uart commandSerial(PB_11, PB_10); // RX, TX

MotionCommandReceiver commandReceiver(kMotionCommandLimits);

TiltMonitor tiltMonitor(
    kTiltTripThresholdRad,
    kTiltRecoveryThresholdRad);

void processCommandSerial()
{
    while (commandSerial.available() > 0) {
        const int value = commandSerial.read();
        if (value < 0) {
            break;
        }

        MotionCommandProtocol::Packet packet{};

        if (commandReceiver.pushByte(
                static_cast<uint8_t>(value), packet)) {

            // Timestamp the validated reference at admission.
            motionCommandArbiter.acceptExternalCommand(
                {packet.velocity, packet.steering}, millis());
        }
    }
}

void captureCanStatsSnapshot(CanStatsSnapshot& snapshot)
{
    snapshot.timestampUs = micros();

    snapshot.driver = canBus.stats();

    for (std::size_t i = 0;
         i < CanStatsSnapshot::kRequestCount;
         ++i)
    {
        snapshot.requests[i] =
            motorController.telemetryStats(
                static_cast<OdescTelemetryRequest>(i));
    }

    snapshot.controller = CanControllerStatus{};

    auto& controller = snapshot.controller;

    FDCAN_ErrorCountersTypeDef counters{};

    controller.errorCountersValid =
        canBus.getErrorCounters(counters);

    if (controller.errorCountersValid)
    {
        controller.tec =
            static_cast<uint8_t>(counters.TxErrorCnt);

        controller.rec =
            static_cast<uint8_t>(counters.RxErrorCnt);

        controller.cel =
            static_cast<uint8_t>(counters.ErrorLogging);

        controller.rxErrorPassive =
            counters.RxErrorPassive != 0;
    }

    FDCAN_ProtocolStatusTypeDef status{};

    controller.protocolStatusValid =
        canBus.getProtocolStatus(status);

    if (controller.protocolStatusValid)
    {
        controller.lec =
            static_cast<uint8_t>(status.LastErrorCode);

        controller.activity =
            static_cast<uint8_t>(status.Activity);

        controller.errorPassive =
            status.ErrorPassive != 0;

        controller.warning =
            status.Warning != 0;

        controller.busOff =
            status.BusOff != 0;
    }
}

void updateObservabilityDump()
{
    switch (observabilityDump.state())
    {
    case ObservabilityDumpState::IDLE:
        return;

    case ObservabilityDumpState::FAST:
        fastFlightDumpPublisher.update(
            fastFlightRecorder,
            Serial);

        if (!fastFlightDumpPublisher.active())
        {
            observabilityDump.stop();
            debugTransaction.finishDump(fastFlightDumpPublisher.result(),
                fastFlightDumpPublisher.publishedRecordCount());
        }

        return;

    case ObservabilityDumpState::SLOW:
        slowFlightDumpPublisher.update(
            slowFlightRecorder,
            Serial);

        if (!slowFlightDumpPublisher.active())
        {
            observabilityDump.stop();
            debugTransaction.finishDump(slowFlightDumpPublisher.result(),
                slowFlightDumpPublisher.publishedRecordCount());
        }

        return;

    case ObservabilityDumpState::EVENTS:
        eventDumpPublisher.update(
            eventRecorder,
            Serial);

        if (!eventDumpPublisher.active())
        {
            observabilityDump.stop();
            debugTransaction.finishDump(eventDumpPublisher.result(),
                eventDumpPublisher.publishedRecordCount());
        }

        return;

    case ObservabilityDumpState::CAN_STATS:
        canStatsPublisher.update(
            Serial,
            debugResponseWriter,
            debugResponseBuffer,
            sizeof(debugResponseBuffer));

        if (!canStatsPublisher.active())
        {
            observabilityDump.stop();
            debugTransaction.finishDump(canStatsPublisher.result(),
                canStatsPublisher.publishedRecordCount());
        }

        return;

    case ObservabilityDumpState::MOTOR_STATUS:
        motorStatusPublisher.update(
            Serial,
            debugResponseWriter,
            debugResponseBuffer,
            sizeof(debugResponseBuffer));

        if (!motorStatusPublisher.active())
        {
            observabilityDump.stop();
            debugTransaction.finishDump(motorStatusPublisher.result(),
                motorStatusPublisher.publishedRecordCount());
        }

        return;

    case ObservabilityDumpState::COMMANDS:
        commandDiscoveryPublisher.update(
            Serial,
            debugResponseWriter,
            debugResponseBuffer,
            sizeof(debugResponseBuffer));

        if (!commandDiscoveryPublisher.active())
        {
            observabilityDump.stop();
            debugTransaction.finishDump(commandDiscoveryPublisher.result(),
                commandDiscoveryPublisher.publishedRecordCount());
        }

        return;

    case ObservabilityDumpState::PARAM_DESCRIPTORS:
        parameterDiscoveryPublisher.update(
            Serial,
            debugResponseWriter,
            debugResponseBuffer,
            sizeof(debugResponseBuffer));

        if (!parameterDiscoveryPublisher.active())
        {
            observabilityDump.stop();
            debugTransaction.finishDump(parameterDiscoveryPublisher.result(),
                parameterDiscoveryPublisher.publishedRecordCount());
        }

        return;

    case ObservabilityDumpState::RECORD_SCHEMAS:
        recordSchemaDiscoveryPublisher.update(
            Serial,
            debugResponseWriter,
            debugResponseBuffer,
            sizeof(debugResponseBuffer));

        if (!recordSchemaDiscoveryPublisher.active())
        {
            observabilityDump.stop();
            debugTransaction.finishDump(recordSchemaDiscoveryPublisher.result(),
                recordSchemaDiscoveryPublisher.publishedRecordCount());
        }

        return;
    }
}

DebugError startObservabilityDump(ObservabilityDumpState state)
{
    if (debugResponseWriter.busy())
        return DebugError::INTERNAL_ERROR;

    if (observabilityDump.active())
        return DebugError::INTERNAL_ERROR;

    switch (state)
    {
    case ObservabilityDumpState::FAST:
        if (!fastFlightRecorder.frozen())
            return DebugError::INVALID_STATE;

        if (!fastFlightDumpPublisher.start())
            return DebugError::INTERNAL_ERROR;
        break;

    case ObservabilityDumpState::SLOW:
        if (!slowFlightRecorder.frozen())
            return DebugError::INVALID_STATE;

        if (!slowFlightDumpPublisher.start())
            return DebugError::INTERNAL_ERROR;
        break;

    case ObservabilityDumpState::EVENTS:
        if (!eventDumpPublisher.start(eventRecorder))
            return DebugError::INTERNAL_ERROR;
        break;

    case ObservabilityDumpState::CAN_STATS:
        if (!canBusInitialized)
            return DebugError::NOT_AVAILABLE;

        if (!canStatsPublisher.start(debugResponseWriter))
            return DebugError::INTERNAL_ERROR;

        captureCanStatsSnapshot(
            canStatsPublisher.snapshot());

        break;

    case ObservabilityDumpState::MOTOR_STATUS:
        if (!motorStatusPublisher.start(debugResponseWriter, millis(),
                motorController, lastRobotCycle, kWheelFeedbackTimeoutMs))
            return DebugError::INTERNAL_ERROR;
        break;

    case ObservabilityDumpState::COMMANDS:
        if (!commandDiscoveryPublisher.start(debugResponseWriter))
            return DebugError::INTERNAL_ERROR;
        break;

    case ObservabilityDumpState::PARAM_DESCRIPTORS:
        if (!parameterDiscoveryPublisher.start(debugResponseWriter))
            return DebugError::INTERNAL_ERROR;
        break;

    case ObservabilityDumpState::RECORD_SCHEMAS:
        if (!recordSchemaDiscoveryPublisher.start(debugResponseWriter))
            return DebugError::INTERNAL_ERROR;
        break;

    case ObservabilityDumpState::IDLE:
        return DebugError::INTERNAL_ERROR;
    }

    if (!observabilityDump.start(state))
    {
        // Defensive rollback. This should not normally happen.
        if (state == ObservabilityDumpState::FAST)
            fastFlightDumpPublisher.reset();
        else if (state == ObservabilityDumpState::SLOW)
            slowFlightDumpPublisher.reset();
        else if (state == ObservabilityDumpState::EVENTS)
            eventDumpPublisher.reset();
        else if (state == ObservabilityDumpState::CAN_STATS)
            canStatsPublisher.reset(debugResponseWriter);
        else if (state == ObservabilityDumpState::MOTOR_STATUS)
            motorStatusPublisher.reset(debugResponseWriter);
        else if (state == ObservabilityDumpState::COMMANDS)
            commandDiscoveryPublisher.reset(debugResponseWriter);
        else if (state == ObservabilityDumpState::PARAM_DESCRIPTORS)
            parameterDiscoveryPublisher.reset(debugResponseWriter);
        else if (state == ObservabilityDumpState::RECORD_SCHEMAS)
            recordSchemaDiscoveryPublisher.reset(debugResponseWriter);

        return DebugError::INTERNAL_ERROR;
    }

    return DebugError::NONE;
}

void updateDebugResponse()
{
    if (!observabilityDump.active())
        debugTransaction.update(Serial, debugResponseWriter,
            debugResponseBuffer, sizeof(debugResponseBuffer));
}

void dispatchDebugCommand(const ParsedDebugCommand& parsed)
{
    debugTransaction.start(parsed.commandId);
    DebugError error = DebugError::NONE;
    if (parsed.status != DebugParseStatus::OK)
    {
        error = parsed.status == DebugParseStatus::OVERFLOW ? DebugError::OVERFLOW
            : parsed.status == DebugParseStatus::INVALID_ARGUMENTS ? DebugError::INVALID_ARGUMENTS
            : DebugError::INVALID_COMMAND;
        debugTransaction.finish(error, 0);
        return;
    }
    // A requested capture owns both buffers until its test terminates.
    if (motionTestFlightCapture.active() &&
        (parsed.type == DebugCommand::CLEAR_FLIGHT ||
         parsed.type == DebugCommand::REARM_FLIGHT ||
         parsed.type == DebugCommand::SNAPSHOT_FAST ||
         parsed.type == DebugCommand::SNAPSHOT_SLOW ||
         parsed.type == DebugCommand::DUMP_FAST ||
         parsed.type == DebugCommand::DUMP_SLOW))
    {
        debugTransaction.finish(DebugError::INVALID_STATE, 0);
        return;
    }
    switch (parsed.type)
    {
    case DebugCommand::DUMP_EVENTS:
        error = startObservabilityDump(ObservabilityDumpState::EVENTS);
        if (error == DebugError::NONE) return;
        break;
    case DebugCommand::DUMP_FAST:
        error = startObservabilityDump(ObservabilityDumpState::FAST);
        if (error == DebugError::NONE) return;
        break;
    case DebugCommand::DUMP_SLOW:
        error = startObservabilityDump(ObservabilityDumpState::SLOW);
        if (error == DebugError::NONE) return;
        break;
    case DebugCommand::GET_MOTOR_STATUS:
        error = startObservabilityDump(ObservabilityDumpState::MOTOR_STATUS);
        if (error == DebugError::NONE) return;
        break;
    case DebugCommand::GET_CAN_STATS:
        error = startObservabilityDump(ObservabilityDumpState::CAN_STATS);
        if (error == DebugError::NONE) return;
        break;
    case DebugCommand::GET_COMMANDS:
        error = startObservabilityDump(ObservabilityDumpState::COMMANDS);
        if (error == DebugError::NONE) return;
        break;
    case DebugCommand::GET_PARAM_DESCRIPTORS:
        error = startObservabilityDump(ObservabilityDumpState::PARAM_DESCRIPTORS);
        if (error == DebugError::NONE) return;
        break;
    case DebugCommand::GET_RECORD_SCHEMAS:
        error = startObservabilityDump(ObservabilityDumpState::RECORD_SCHEMAS);
        if (error == DebugError::NONE) return;
        break;
    case DebugCommand::CLEAR_FLIGHT:
        motionTestFlightCapture.invalidateFrozenCapture();
        fastFlightRecorder.clear();
        slowFlightRecorder.clear();
        break;
    case DebugCommand::REARM_FLIGHT:
        motionTestFlightCapture.invalidateFrozenCapture();
        fastFlightRecorder.rearm();
        slowFlightRecorder.rearm();
        break;
    case DebugCommand::SNAPSHOT_FAST:
        if (!fastFlightRecorder.frozen()) fastFlightRecorder.freeze();
        break;
    case DebugCommand::SNAPSHOT_SLOW:
        if (!slowFlightRecorder.frozen()) slowFlightRecorder.freeze();
        break;
    case DebugCommand::GET_FLIGHT_STATUS:
    {
        const auto status = captureFlightRecorderStatus(
            fastFlightRecorder, slowFlightRecorder, motionTestFlightCapture);
        const auto length = serializeFlightRecorderStatus(status,
            debugResponseBuffer, sizeof(debugResponseBuffer));
        if (length && debugResponseWriter.begin(debugResponseBuffer, length))
        {
            debugTransaction.dataStarted();
            return;
        }
        error = DebugError::INTERNAL_ERROR;
        break;
    }
    case DebugCommand::START_MOTION_TEST:
    {
        const auto result = motionTestStartHandoff.submit(
            parsed.motionStep, parsed.receivedAtMs, motionCommandArbiter,
            robotController.mode() == RobotMode::ACTIVE, parsed.captureFlight);
        if (result == MotionTestRequestResult::QUEUED)
            return; // Keep the transaction executing until the control cycle.
        error = motionTestStartError(result);
        break;
    }
    case DebugCommand::ABORT_MOTION_TEST:
        motionCommandArbiter.abortTest(millis());
        // The serialized abort happens between cycles; keep the last sample
        // already recorded and freeze before exposing the terminal status.
        motionTestFlightCapture.finishIfTerminal(motionCommandArbiter.testStatus(),
            fastFlightRecorder, slowFlightRecorder);
        break;
    case DebugCommand::GET_ROBOT_STATUS:
    {
        const auto length = serializeRobotStatus(lastRobotCycle, millis(),
            debugResponseBuffer, sizeof(debugResponseBuffer));
        if (length && debugResponseWriter.begin(debugResponseBuffer, length))
        {
            debugTransaction.dataStarted();
            return;
        }
        error = DebugError::INTERNAL_ERROR;
        break;
    }
    case DebugCommand::GET_MOTION_TEST_STATUS:
    {
        const auto status = captureMotionTestStatus(
            motionCommandArbiter, lastMotionCommandOwner);
        const auto length = serializeMotionTestStatus(status,
            debugResponseBuffer, sizeof(debugResponseBuffer));
        if (length && debugResponseWriter.begin(debugResponseBuffer, length))
        {
            debugTransaction.dataStarted();
            return;
        }
        error = DebugError::INTERNAL_ERROR;
        break;
    }
    case DebugCommand::GET_FIRMWARE_INFO:
    {
        const auto length = serializeFirmwareInfo(
            debugResponseBuffer, sizeof(debugResponseBuffer));
        if (length && debugResponseWriter.begin(debugResponseBuffer, length))
        {
            debugTransaction.dataStarted();
            return;
        }
        error = DebugError::INTERNAL_ERROR;
        break;
    }
    case DebugCommand::GET_PARAMS:
    {
        const auto length = serializeControlParams(robotController.controlParams(),
            debugResponseBuffer, sizeof(debugResponseBuffer));
        if (length && debugResponseWriter.begin(debugResponseBuffer, length))
        {
            debugTransaction.dataStarted();
            return;
        }
        error = DebugError::INTERNAL_ERROR;
        break;
    }
    case DebugCommand::EVENTS_ON:
        if (liveEventPublisher.failed())
            error = DebugError::INTERNAL_ERROR;
        else
            liveEventPublisher.enable();
        break;
    case DebugCommand::EVENTS_OFF:
        liveEventPublisher.disable();
        break;
    case DebugCommand::SET_PARAMS:
        if (robotController.mode() != RobotMode::IDLE)
            error = DebugError::INVALID_STATE;
        else if (!robotController.updateControlParams(parsed.params, parsed.paramsMask))
            error = DebugError::INVALID_VALUE;
        break;
    default:
        error = DebugError::INVALID_COMMAND;
        break;
    }
    debugTransaction.finish(error, 0);
    return;

}

void serviceDebugSerial()
{
    debugSerialCoordinator.update(
        Serial,
        millis(),
        debugTransaction,
        liveEventPublisher.busy(),
        dispatchDebugCommand,
        []()
        {
            updateObservabilityDump();
            updateDebugResponse();
        },
        [](bool allowNewRecord)
        {
            liveEventPublisher.update(eventRecorder, Serial, allowNewRecord);
        });
}

}

void setup()
{
    pinMode(LED_BUILTIN, OUTPUT);
    digitalWrite(LED_BUILTIN, HIGH);

    Serial.begin(kDebugBaudRate);

    if (!canBus.begin())
    {
        Serial.println("ERROR CANBUS_INIT_FAILED");

        while (true)
        {
            serviceDebugSerial();
            delay(1);
        }
    }

    canBusInitialized = true;

    if (!imu.begin())
    {
        Serial.println("ERROR IMU_INIT_FAILED");

        while (true)
        {
            serviceDebugSerial();
            delay(1);
        }
    }
    Serial.println("IMU_INIT_OK");

    commandSerial.begin(kCommandBaudRate);

    // The physical selector is observed only. Motion remains UART-only.
    motionCommandArbiter.setSelection(MotionSourceSelection::NORMAL, millis());

    pinMode(kEnablePin, INPUT_PULLDOWN);
    pinMode(kSafetyResetPin, INPUT_PULLDOWN);
    pinMode(kTestSelectPin, INPUT_PULLDOWN);
}

void loop()
{
    processCommandSerial();

    const uint32_t nowMs = millis();

    // Housekeeping CAN: non aspetta il control cycle.
    motorController.update(nowMs);

    imu.update();

    const HealthState imuHealth = imu.health();

    if (imuHealth == HealthState::FAULT &&
        previousImuHealth != HealthState::FAULT)
    {
        eventRecorder.record(
            micros(),
            EventId::IMU_FAULT,
            EventSeverity::ERROR
        );
    }

    previousImuHealth = imuHealth;

    const uint32_t nowUs = micros();
    const uint32_t elapsedUs = nowUs - lastControlUs;

    if (elapsedUs < kControlPeriodUs)
    {
        // Schedule CAN telemetry requests outside the control cycle.
        motorController.updateTelemetry(millis());

        serviceDebugSerial();
        return;
    }

    const HealthState controlHealth =
        controlWatchdog.update(elapsedUs);

    if (elapsedUs > kControlOverrunUs)
    {
        eventRecorder.record(
            nowUs,
            EventId::CONTROL_OVERRUN,
            EventSeverity::WARNING
        );

        // A missed control interval cannot be recovered.
        // Resync instead of running catch-up cycles.
        lastControlUs = nowUs;
    }
    else
    {
        // Preserve the nominal schedule under normal timing jitter.
        lastControlUs += kControlPeriodUs;
    }

    const float dt =
        static_cast<float>(elapsedUs) * 1.0e-6f;

    if (imuHealth == HealthState::OK &&
        controlHealth == HealthState::OK)
    {
        attitude =
            attitudeEstimator.update(imu.sample(), dt);
    }

    const HealthState motorHealth =
        getMotorHealth(
            motorController.status(),
            nowMs,
            kMotorHeartbeatTimeoutMs);

    if (motorHealth == HealthState::OK)
    {
        motorWasAvailable = true;
    }

    if (motorWasAvailable &&
        motorHealth == HealthState::UNAVAILABLE &&
        previousMotorHealth != HealthState::UNAVAILABLE)
    {
        eventRecorder.record(
            micros(),
            EventId::MOTOR_HEARTBEAT_LOST,
            EventSeverity::ERROR
        );
    }

    if (motorHealth == HealthState::FAULT &&
        previousMotorHealth != HealthState::FAULT)
    {
        eventRecorder.record(
            micros(),
            EventId::MOTOR_FAULT,
            EventSeverity::ERROR
        );
    }

    previousMotorHealth = motorHealth;

    const bool physicalTiltExceeded =
        tiltMonitor.update(attitude.pitch);

    const bool attitudeInitialized = attitudeEstimator.initialized();
    const bool tiltExceeded = !attitudeInitialized || physicalTiltExceeded;

    if (physicalTiltExceeded && !previousPhysicalTiltExceeded)
    {
        eventRecorder.record(
            micros(),
            EventId::TILT_EXCEEDED,
            EventSeverity::ERROR
        );
    }

    previousPhysicalTiltExceeded = physicalTiltExceeded;

    safetyInputs.update(
        digitalRead(kEnablePin) == HIGH,
        digitalRead(kSafetyResetPin) == HIGH,
        millis());

    const bool resetInvalidTorqueFault =
        invalidTorqueFault &&
        safetyInputs.resetRequested() &&
        !safetyInputs.enableRequested();

    SafetyStatus safetyStatus{
        .imu = imuHealth,
        .motorController = motorHealth,
        .wheelFeedback =
            motorController.wheelSpeedsFresh(nowMs, kWheelFeedbackTimeoutMs)
                ? HealthState::OK
                : HealthState::UNAVAILABLE,
        .control = (invalidTorqueFault && !resetInvalidTorqueFault)
            ? HealthState::FAULT
            : controlHealth,
        .tiltExceeded = tiltExceeded,
        .enableRequested = safetyInputs.enableRequested(),
        .resetRequested = safetyInputs.resetRequested()
    };

    // PB3 uses a pull-down: open = NORMAL, closed = TEST.
    const bool testRequested = digitalRead(kTestSelectPin) == HIGH;
    const auto physicalPosition = motionModeSelector.update(testRequested, millis());
    const uint32_t inputTimestampUs = micros();
    physicalInputEvents.observe(inputTimestampUs, safetyStatus.enableRequested,
        safetyStatus.resetRequested, eventRecorder);
    physicalInputEvents.observeSelector(inputTimestampUs, physicalPosition, eventRecorder);

    const RobotState robotState{
        .pitch = attitude.pitch,
        .pitchRate = attitude.pitchRate,
        .yaw = attitude.yaw,
        .yawRate = attitude.yawRate,
        .leftWheelSpeed = motorController.leftWheelSpeedRadS(),
        .rightWheelSpeed = motorController.rightWheelSpeedRadS()
    };

    MotionArbitrationResult motionResult{};
    const ActuatorCommand actuatorCommand =
        robotController.updateWithCommandProvider(
            robotState,
            safetyStatus,
            dt,
            [&](RobotMode mode)
            {
                const bool captureRequested =
                    motionTestStartHandoff.pendingCaptureRequested();
                const auto startResult = motionTestStartHandoff.consume(
                    motionCommandArbiter, nowMs, mode == RobotMode::ACTIVE);
                // Rearm only after admission, before recording this cycle.
                if (motionTestFlightCapture.onStartResult(startResult, captureRequested,
                        fastFlightRecorder, slowFlightRecorder))
                    slowFlightDecimator.reset();

                if (startResult != MotionTestRequestResult::NO_REQUEST)
                    debugTransaction.finish(motionTestStartError(startResult), 0);

                motionResult = motionCommandArbiter.update(
                    nowMs, nowUs, mode == RobotMode::ACTIVE);
                return motionResult.command;
            });

    lastMotionCommandOwner = motionResult.owner;
    const MotionCommand& effectiveCommand = motionResult.command;
    const bool commandFresh = motionResult.externalCommandFresh;
    const bool commandTimedOut = motionResult.externalCommandTimedOut;

    if (commandTimedOut && !previousCommandTimedOut)
    {
        eventRecorder.record(
            micros(),
            EventId::COMMAND_TIMEOUT,
            EventSeverity::WARNING
        );
    }

    previousCommandTimedOut = commandTimedOut;

    FastFlightSample fastSample{};

    fastSample.pitch =
        encodeFlightValue(
            robotState.pitch,
            kAngleScale);

    fastSample.pitchRate =
        encodeFlightValue(
            robotState.pitchRate,
            kAngularRateScale);

    fastSample.yaw =
        encodeFlightValue(
            robotState.yaw,
            kAngleScale);

    fastSample.yawRate =
        encodeFlightValue(
            robotState.yawRate,
            kAngularRateScale);

    fastSample.leftWheelSpeed =
        encodeFlightValue(
            robotState.leftWheelSpeed,
            kWheelSpeedScale);

    fastSample.rightWheelSpeed =
        encodeFlightValue(
            robotState.rightWheelSpeed,
            kWheelSpeedScale);

    fastSample.leftTorque =
        encodeFlightValue(
            actuatorCommand.leftTorque,
            kTorqueScale);

    fastSample.rightTorque =
        encodeFlightValue(
            actuatorCommand.rightTorque,
            kTorqueScale);

    fastFlightRecorder.record(
        nowUs,
        fastSample);

    const RobotMode currentRobotMode =
        robotController.mode();

    if (resetInvalidTorqueFault &&
        currentRobotMode == RobotMode::IDLE &&
        safetyStatus.control == HealthState::OK)
    {
        invalidTorqueFault = false;
    }

    if (slowFlightDecimator.tick())
    {
        SlowFlightSample slowSample{};

        const ControlDiagnostics& controlDiagnostics =
            robotController.diagnostics();

        slowSample.pitch =
            encodeFlightValue(
                robotState.pitch,
                kAngleScale);

        slowSample.pitchRate =
            encodeFlightValue(
                robotState.pitchRate,
                kAngularRateScale);

        slowSample.yaw =
            encodeFlightValue(
                robotState.yaw,
                kAngleScale);

        slowSample.yawRate =
            encodeFlightValue(
                robotState.yawRate,
                kAngularRateScale);

        slowSample.leftWheelSpeed =
            encodeFlightValue(
                robotState.leftWheelSpeed,
                kWheelSpeedScale);

        slowSample.rightWheelSpeed =
            encodeFlightValue(
                robotState.rightWheelSpeed,
                kWheelSpeedScale);

        slowSample.commandVelocity =
            encodeFlightValue(
                effectiveCommand.velocity,
                kVelocityScale);

        slowSample.commandSteering =
            encodeFlightValue(
                effectiveCommand.steering,
                kAngularRateScale);

        slowSample.speedIntegralTorque =
            encodeFlightValue(
                controlDiagnostics.speedIntegralTorque,
                kTorqueScale);

        slowSample.robotMode =
            static_cast<uint8_t>(currentRobotMode);

        uint8_t statusFlags = 0;

        if (imuHealth == HealthState::OK)
            statusFlags |= SLOW_IMU_OK;

        if (motorHealth == HealthState::OK)
            statusFlags |= SLOW_MOTOR_OK;

        if (safetyStatus.wheelFeedback == HealthState::OK)
            statusFlags |= SLOW_WHEEL_FEEDBACK_OK;

        if (controlHealth == HealthState::OK)
            statusFlags |= SLOW_CONTROL_OK;

        if (commandFresh)
            statusFlags |= SLOW_COMMAND_FRESH;

        if (tiltExceeded)
            statusFlags |= SLOW_TILT_EXCEEDED;

        if (safetyInputs.enableRequested())
            statusFlags |= SLOW_ENABLE_REQUESTED;

        if (safetyInputs.resetRequested())
            statusFlags |= SLOW_RESET_REQUESTED;

        slowSample.statusFlags = statusFlags;

        slowFlightRecorder.record(
            nowUs,
            slowSample);
    }

    if (currentRobotMode != previousRobotMode)
    {
        if (currentRobotMode == RobotMode::SAFE_STOP)
        {
            eventRecorder.record(
                micros(),
                EventId::SAFE_STOP_ENTERED,
                EventSeverity::ERROR
            );

            fastFlightRecorder.freeze();
            slowFlightRecorder.freeze();
        }
        else if (currentRobotMode == RobotMode::FAULT)
        {
            eventRecorder.record(
                micros(),
                EventId::FAULT_ENTERED,
                EventSeverity::CRITICAL
            );

            fastFlightRecorder.freeze();
            slowFlightRecorder.freeze();
        }
    }

    // For control-cycle completion or permission loss, include this cycle's
    // samples and never undo a freeze already performed by the fault path.
    motionTestFlightCapture.finishIfTerminal(motionCommandArbiter.testStatus(),
        fastFlightRecorder, slowFlightRecorder);

    if ((previousRobotMode == RobotMode::SAFE_STOP ||
        previousRobotMode == RobotMode::FAULT) &&
        currentRobotMode == RobotMode::IDLE)
    {
        attitudeEstimator.reset();
        attitude = {};
    }

    previousRobotMode = currentRobotMode;

    motorController.apply(actuatorCommand);

    if (motorController.lastApplyResult().invalidTorque)
    {
        invalidTorqueFault = true;
    }

    lastRobotCycle = captureRobotStatus(millis(), currentRobotMode, safetyStatus,
        robotController.enableReleaseRequired(), attitudeInitialized, invalidTorqueFault,
        actuatorCommand.driveEnabled, physicalPosition, commandFresh);
}
