#include <unity.h>
#include <limits>

#include "../../src/motor/OdescMotorController.h"
#include "../../src/motor/OdescCanProtocol.h"

namespace
{
constexpr OdescAxisMapping kLeftAxis{1, OdescAxisDirection::Normal};
constexpr OdescAxisMapping kRightAxis{2, OdescAxisDirection::Normal};
constexpr OdescAxisMapping kInvertedLeft{0, OdescAxisDirection::Inverted};
constexpr OdescAxisMapping kNormalRight{1, OdescAxisDirection::Normal};
}

class FakeCanBus : public CanBus
{
public:
    bool send(const CanFrame& frame) override
    {
        TEST_ASSERT_LESS_THAN_INT(8, frameCount);
        const int index = frameCount++;
        frames[index] = frame;
        return (failureMask & (1u << index)) == 0;
    }

    bool receive(CanFrame& frame) override
    {
        if (rxFrameIndex >= rxFrameCount)
        {
            return false;
        }

        frame = rxFrames[rxFrameIndex++];
        return true;
    }

    uint8_t failureMask = 0; // One bit per attempted send, including failed enqueues.
    CanFrame frames[8]{};
    int frameCount = 0;

    CanFrame rxFrames[8]{};
    int rxFrameCount = 0;
    int rxFrameIndex = 0;
};

void test_disabled_boot_without_heartbeats_requests_idle()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    ActuatorCommand command{
        .driveEnabled = false,
        .leftTorque = 10.0f,
        .rightTorque = -10.0f
    };

    motorController.apply(command);

    TEST_ASSERT_EQUAL(2, canBus.frameCount);
    TEST_ASSERT_EQUAL(1, motorController.leftRequests().lastRequestedState);
    TEST_ASSERT_EQUAL(1, motorController.rightRequests().lastRequestedState);
}

void test_enabling_drive_requests_closed_loop_and_sends_zero_torque()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    ActuatorCommand command{
        .driveEnabled = true,
        .leftTorque = 1.0f,
        .rightTorque = -1.0f
    };

    motorController.apply(command);

    TEST_ASSERT_EQUAL(4, canBus.frameCount);

    // Request CLOSED_LOOP_CONTROL on both axes.
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[0].id);

    TEST_ASSERT_EQUAL_HEX8(
        0x08,
        canBus.frames[0].data[0]);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[1].id);

    TEST_ASSERT_EQUAL_HEX8(
        0x08,
        canBus.frames[1].data[0]);

    // CLOSED_LOOP_CONTROL has not been confirmed yet:
    // torque must remain zero.
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[2].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[2].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[2].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[2].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[2].data[3]);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[3].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[3].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[3].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[3].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[3].data[3]);
}

void test_disable_splits_zero_and_idle_across_ticks()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    ActuatorCommand enabledCommand{
        .driveEnabled = true,
        .leftTorque = 1.0f,
        .rightTorque = -1.0f
    };

    ActuatorCommand disabledCommand{
        .driveEnabled = false,
        .leftTorque = 0.0f,
        .rightTorque = 0.0f
    };

    // First enter the enabled state.
    motorController.apply(enabledCommand);

    // Ignore frames generated during enable.
    canBus.frameCount = 0;

    motorController.apply(disabledCommand);
    motorController.apply(disabledCommand);
    TEST_ASSERT_EQUAL(2, canBus.frameCount);
    motorController.update(1);
    motorController.apply(disabledCommand);
    motorController.apply(disabledCommand);
    TEST_ASSERT_EQUAL(4, canBus.frameCount);
}

void test_enabled_drive_sends_only_torque_on_subsequent_updates()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    ActuatorCommand firstCommand{
        .driveEnabled = true,
        .leftTorque = 1.0f,
        .rightTorque = -1.0f
    };

    motorController.apply(firstCommand);

    // Ignore frames generated while entering CLOSED_LOOP.
    canBus.frameCount = 0;

    ActuatorCommand secondCommand{
        .driveEnabled = true,
        .leftTorque = 2.0f,
        .rightTorque = -2.0f
    };

    motorController.apply(secondCommand);

    TEST_ASSERT_EQUAL(2, canBus.frameCount);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[0].id);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[1].id);
}

void test_update_receives_left_heartbeat()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    canBus.rxFrames[0] = CanFrame{
        .id = OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kHeartbeat),
        .data = {
            0x00, 0x00, 0x00, 0x00,
            0x08, 0x00, 0x00, 0x00
        },
        .length = 8
    };

    canBus.rxFrameCount = 1;

    motorController.update(1234);

    const OdescMotorStatus& status =
        motorController.status();

    TEST_ASSERT_EQUAL_UINT32(
        1234,
        status.left.lastHeartbeatMs);

    TEST_ASSERT_EQUAL_UINT32(
        0,
        status.right.lastHeartbeatMs);

    TEST_ASSERT_TRUE(
        status.left.heartbeatReceived);

    TEST_ASSERT_EQUAL_HEX32(
        0,
        status.left.axisError);

    TEST_ASSERT_EQUAL(
        OdescCanProtocol::kAxisStateClosedLoopControl,
        status.left.axisState);

    // Nothing received from the right axis.
    TEST_ASSERT_FALSE(
        status.right.heartbeatReceived);
}

void test_update_receives_both_heartbeats()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    canBus.rxFrames[0] = CanFrame{
        .id = OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kHeartbeat),
        .data = {
            0x00, 0x00, 0x00, 0x00,
            0x08, 0x00, 0x00, 0x00
        },
        .length = 8
    };

    canBus.rxFrames[1] = CanFrame{
        .id = OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kHeartbeat),
        .data = {
            0x34, 0x12, 0x00, 0x00,
            0x01, 0x00, 0x00, 0x00
        },
        .length = 8
    };

    canBus.rxFrameCount = 2;

    motorController.update(1000);

    const OdescMotorStatus& status =
        motorController.status();

    // Left axis
    TEST_ASSERT_TRUE(
        status.left.heartbeatReceived);

    TEST_ASSERT_EQUAL_HEX32(
        0,
        status.left.axisError);

    TEST_ASSERT_EQUAL(
        OdescCanProtocol::kAxisStateClosedLoopControl,
        status.left.axisState);

    // Right axis
    TEST_ASSERT_TRUE(
        status.right.heartbeatReceived);

    TEST_ASSERT_EQUAL_HEX32(
        0x00001234,
        status.right.axisError);

    TEST_ASSERT_EQUAL(
        OdescCanProtocol::kAxisStateIdle,
        status.right.axisState);
}

void test_heartbeat_freshness()
{
    OdescAxisStatus status{
        .heartbeatReceived = true,
        .lastHeartbeatMs = 1000,
        .axisError = 0,
        .axisState = OdescCanProtocol::kAxisStateClosedLoopControl
    };

    TEST_ASSERT_TRUE(
        isHeartbeatFresh(status, 1050, 100));

    TEST_ASSERT_TRUE(
        isHeartbeatFresh(status, 1100, 100));

    TEST_ASSERT_FALSE(
        isHeartbeatFresh(status, 1101, 100));
}

void test_heartbeat_never_received_is_not_fresh()
{
    OdescAxisStatus status{};

    TEST_ASSERT_FALSE(
        isHeartbeatFresh(status, 1000, 100));
}

void test_heartbeat_freshness_handles_uint32_wraparound()
{
    OdescAxisStatus status{
        .heartbeatReceived = true,
        .lastHeartbeatMs = 0xFFFFFFF0,
        .axisError = 0,
        .axisState = OdescCanProtocol::kAxisStateClosedLoopControl
    };

    // 0xFFFFFFF0 -> 0x00000010 = 32 ms
    TEST_ASSERT_TRUE(
        isHeartbeatFresh(status, 0x00000010, 100));

    // 0xFFFFFFF0 -> 0x00000060 = 112 ms
    TEST_ASSERT_FALSE(
        isHeartbeatFresh(status, 0x00000060, 100));
}

void test_axis_health()
{
    OdescAxisStatus status{};

    // No heartbeat received.
    TEST_ASSERT_EQUAL(
        static_cast<int>(HealthState::UNAVAILABLE),
        static_cast<int>(
            getAxisHealth(status, 1000, 100)));

    // Fresh heartbeat, no error.
    status.heartbeatReceived = true;
    status.lastHeartbeatMs = 1000;
    status.axisError = 0;

    TEST_ASSERT_EQUAL(
        static_cast<int>(HealthState::OK),
        static_cast<int>(
            getAxisHealth(status, 1050, 100)));

    // Fresh heartbeat, but ODESC reports an error.
    status.axisError = 0x01;

    TEST_ASSERT_EQUAL(
        static_cast<int>(HealthState::FAULT),
        static_cast<int>(
            getAxisHealth(status, 1050, 100)));

    // Error is present, but heartbeat is now stale.
    status.axisError = 0x01;

    TEST_ASSERT_EQUAL(
        static_cast<int>(HealthState::UNAVAILABLE),
        static_cast<int>(
            getAxisHealth(status, 1200, 100)));
}

void test_motor_health()
{
    OdescMotorStatus status{};

    // No heartbeat from either axis.
    TEST_ASSERT_EQUAL(
        static_cast<int>(HealthState::UNAVAILABLE),
        static_cast<int>(
            getMotorHealth(status, 1050, 100)));

    // Both axes healthy.
    status.left.heartbeatReceived = true;
    status.left.lastHeartbeatMs = 1000;
    status.left.axisError = 0;

    status.right.heartbeatReceived = true;
    status.right.lastHeartbeatMs = 1000;
    status.right.axisError = 0;

    TEST_ASSERT_EQUAL(
        static_cast<int>(HealthState::OK),
        static_cast<int>(
            getMotorHealth(status, 1050, 100)));

    // One axis unavailable.
    status.right.heartbeatReceived = false;

    TEST_ASSERT_EQUAL(
        static_cast<int>(HealthState::UNAVAILABLE),
        static_cast<int>(
            getMotorHealth(status, 1050, 100)));

    // FAULT has precedence over UNAVAILABLE.
    status.left.axisError = 0x01;

    TEST_ASSERT_EQUAL(
        static_cast<int>(HealthState::FAULT),
        static_cast<int>(
            getMotorHealth(status, 1050, 100)));
}

void test_update_receives_encoder_estimates()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    CanFrame frame{
        .id = OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kGetEncoderEstimates),
        .data = {},
        .length = 8
    };

    OdescCanProtocol::writeFloat32LE(
        frame.data,
        1.5f);

    OdescCanProtocol::writeFloat32LE(
        frame.data + 4,
        2.0f);

    canBus.rxFrames[0] = frame;
    canBus.rxFrameCount = 1;

    motorController.update(1000);

    constexpr float kExpectedSpeed =
        4.0f * 3.14159265358979323846f;

    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f,
        kExpectedSpeed,
        motorController.leftWheelSpeedRadS());

    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f,
        0.0f,
        motorController.rightWheelSpeedRadS());
}

void test_update_receives_bus_voltage()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    CanFrame frame{
        .id = OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kGetBusVoltage),
        .data = {},
        .length = 8
    };

    OdescCanProtocol::writeFloat32LE(
        frame.data,
        24.5f);

    canBus.rxFrames[0] = frame;
    canBus.rxFrameCount = 1;

    motorController.update(1234);

    const OdescMotorStatus& status =
        motorController.status();

    TEST_ASSERT_TRUE(
        status.power.received);

    TEST_ASSERT_EQUAL_UINT32(
        1234,
        status.power.lastUpdateMs);

    TEST_ASSERT_FLOAT_WITHIN(
        0.001f,
        24.5f,
        status.power.busVoltage);
}

void test_wheel_speed_freshness()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    // No encoder data received yet.
    TEST_ASSERT_FALSE(
        motorController.wheelSpeedsFresh(
            1000,
            100));

    CanFrame leftFrame{
        .id = OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kGetEncoderEstimates),
        .data = {},
        .length = 8
    };

    OdescCanProtocol::writeFloat32LE(
        leftFrame.data,
        0.0f);
    OdescCanProtocol::writeFloat32LE(
        leftFrame.data + 4,
        1.0f);

    canBus.rxFrames[0] = leftFrame;
    canBus.rxFrameCount = 1;

    motorController.update(1000);

    // Only left encoder received.
    TEST_ASSERT_FALSE(
        motorController.wheelSpeedsFresh(
            1000,
            100));

    CanFrame rightFrame{
        .id = OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kGetEncoderEstimates),
        .data = {},
        .length = 8
    };

    OdescCanProtocol::writeFloat32LE(
        rightFrame.data,
        0.0f);
    OdescCanProtocol::writeFloat32LE(
        rightFrame.data + 4,
        1.0f);

    canBus.rxFrames[1] = rightFrame;

    // Process only the new frame.
    canBus.rxFrameIndex = 1;
    canBus.rxFrameCount = 2;

    motorController.update(1050);

    // Left age = 50 ms, right age = 0 ms.
    TEST_ASSERT_TRUE(
        motorController.wheelSpeedsFresh(
            1050,
            100));

    // Exactly at timeout is still valid.
    TEST_ASSERT_TRUE(
        motorController.wheelSpeedsFresh(
            1100,
            100));

    // Left is now 101 ms old.
    TEST_ASSERT_FALSE(
        motorController.wheelSpeedsFresh(
            1101,
            100));
}

void test_wheel_speed_freshness_handles_uint32_wraparound()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    CanFrame leftFrame{
        .id = OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kGetEncoderEstimates),
        .data = {},
        .length = 8
    };

    OdescCanProtocol::writeFloat32LE(
        leftFrame.data,
        0.0f);
    OdescCanProtocol::writeFloat32LE(
        leftFrame.data + 4,
        1.0f);

    CanFrame rightFrame{
        .id = OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kGetEncoderEstimates),
        .data = {},
        .length = 8
    };

    OdescCanProtocol::writeFloat32LE(
        rightFrame.data,
        0.0f);
    OdescCanProtocol::writeFloat32LE(
        rightFrame.data + 4,
        1.0f);

    canBus.rxFrames[0] = leftFrame;
    canBus.rxFrames[1] = rightFrame;
    canBus.rxFrameCount = 2;

    motorController.update(0xFFFFFFF0);

    // 0xFFFFFFF0 -> 0x00000010 = 32 ms
    TEST_ASSERT_TRUE(
        motorController.wheelSpeedsFresh(
            0x00000010,
            100));

    // 0xFFFFFFF0 -> 0x00000060 = 112 ms
    TEST_ASSERT_FALSE(
        motorController.wheelSpeedsFresh(
            0x00000060,
            100));
}

void test_closed_loop_confirmed_sends_requested_torque()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    CanFrame leftHeartbeat{};
    leftHeartbeat.id =
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kHeartbeat);
    leftHeartbeat.length = 8;
    leftHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    CanFrame rightHeartbeat{};
    rightHeartbeat.id =
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kHeartbeat);
    rightHeartbeat.length = 8;
    rightHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    canBus.rxFrames[0] = leftHeartbeat;
    canBus.rxFrames[1] = rightHeartbeat;
    canBus.rxFrameCount = 2;

    motorController.update(100);

    ActuatorCommand command{
        .driveEnabled = true,
        .leftTorque = 1.0f,
        .rightTorque = -1.0f
    };

    motorController.apply(command);

    TEST_ASSERT_EQUAL(2, canBus.frameCount);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[0].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[0].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[0].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x80, canBus.frames[0].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x3F, canBus.frames[0].data[3]);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[1].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[1].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[1].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x80, canBus.frames[1].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0xBF, canBus.frames[1].data[3]);
}

void test_lost_closed_loop_sends_zero_torque_and_retries_enable()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    CanFrame leftHeartbeat{};
    leftHeartbeat.id =
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kHeartbeat);
    leftHeartbeat.length = 8;
    leftHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    CanFrame rightHeartbeat{};
    rightHeartbeat.id =
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kHeartbeat);
    rightHeartbeat.length = 8;
    rightHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    canBus.rxFrames[0] = leftHeartbeat;
    canBus.rxFrames[1] = rightHeartbeat;
    canBus.rxFrameCount = 2;

    motorController.update(100);

    ActuatorCommand command{
        .driveEnabled = true,
        .leftTorque = 1.0f,
        .rightTorque = -1.0f
    };

    motorController.apply(command);

    TEST_ASSERT_EQUAL(2, canBus.frameCount);

    // Simulate left axis leaving CLOSED_LOOP_CONTROL.
    CanFrame leftIdleHeartbeat{};
    leftIdleHeartbeat.id =
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kHeartbeat);
    leftIdleHeartbeat.length = 8;
    leftIdleHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateIdle);

    canBus.rxFrames[0] = leftIdleHeartbeat;
    canBus.rxFrameCount = 1;
    canBus.rxFrameIndex = 0;

    motorController.update(200);

    motorController.apply(command);

    TEST_ASSERT_EQUAL(6, canBus.frameCount);

    // CLOSED_LOOP_CONTROL requested again.
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[2].id);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[3].id);

    // Torque is forced to zero.
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[4].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[3]);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[5].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[3]);
}

void test_stale_heartbeat_disables_requested_torque()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    CanFrame leftHeartbeat{};
    leftHeartbeat.id =
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kHeartbeat);
    leftHeartbeat.length = 8;
    leftHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    CanFrame rightHeartbeat{};
    rightHeartbeat.id =
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kHeartbeat);
    rightHeartbeat.length = 8;
    rightHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    canBus.rxFrames[0] = leftHeartbeat;
    canBus.rxFrames[1] = rightHeartbeat;
    canBus.rxFrameCount = 2;

    motorController.update(100);

    ActuatorCommand command{
        .driveEnabled = true,
        .leftTorque = 1.0f,
        .rightTorque = -1.0f
    };

    motorController.apply(command);

    TEST_ASSERT_EQUAL(2, canBus.frameCount);

    // No new heartbeat. At t=301 ms the old heartbeat is stale.
    motorController.update(301);
    motorController.apply(command);

    TEST_ASSERT_EQUAL(6, canBus.frameCount);

    // CLOSED_LOOP_CONTROL is requested again.
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[2].id);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[3].id);

    // Torque is forced to zero.
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[4].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[3]);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[5].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[3]);
}

void test_axis_error_disables_requested_torque()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    CanFrame leftHeartbeat{};
    leftHeartbeat.id =
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kHeartbeat);
    leftHeartbeat.length = 8;
    leftHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    CanFrame rightHeartbeat{};
    rightHeartbeat.id =
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kHeartbeat);
    rightHeartbeat.length = 8;
    rightHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    canBus.rxFrames[0] = leftHeartbeat;
    canBus.rxFrames[1] = rightHeartbeat;
    canBus.rxFrameCount = 2;

    motorController.update(100);

    ActuatorCommand command{
        .driveEnabled = true,
        .leftTorque = 1.0f,
        .rightTorque = -1.0f
    };

    motorController.apply(command);

    TEST_ASSERT_EQUAL(2, canBus.frameCount);

    // New heartbeat: left axis reports an error while still
    // declaring CLOSED_LOOP_CONTROL.
    CanFrame leftErrorHeartbeat{};
    leftErrorHeartbeat.id =
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kHeartbeat);
    leftErrorHeartbeat.length = 8;

    // axisError = 1, little endian.
    leftErrorHeartbeat.data[0] = 0x01;
    leftErrorHeartbeat.data[1] = 0x00;
    leftErrorHeartbeat.data[2] = 0x00;
    leftErrorHeartbeat.data[3] = 0x00;

    leftErrorHeartbeat.data[4] =
        static_cast<uint8_t>(
            OdescCanProtocol::kAxisStateClosedLoopControl);

    canBus.rxFrames[0] = leftErrorHeartbeat;
    canBus.rxFrameCount = 1;
    canBus.rxFrameIndex = 0;

    motorController.update(200);
    motorController.apply(command);

    TEST_ASSERT_EQUAL(6, canBus.frameCount);

    // CLOSED_LOOP_CONTROL is requested again.
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[2].id);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[3].id);

    // Requested torque must not be forwarded.
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            1,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[4].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[4].data[3]);

    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(
            2,
            OdescCanProtocol::kSetInputTorque),
        canBus.frames[5].id);

    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[0]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[1]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[2]);
    TEST_ASSERT_EQUAL_HEX8(0x00, canBus.frames[5].data[3]);
}

void test_power_status_freshness()
{
    OdescPowerStatus status{};

    // Never received.
    TEST_ASSERT_FALSE(
        isPowerStatusFresh(
            status,
            1000,
            100));

    status.received = true;
    status.lastUpdateMs = 1000;

    TEST_ASSERT_TRUE(
        isPowerStatusFresh(
            status,
            1050,
            100));

    // Exactly at timeout is still fresh.
    TEST_ASSERT_TRUE(
        isPowerStatusFresh(
            status,
            1100,
            100));

    TEST_ASSERT_FALSE(
        isPowerStatusFresh(
            status,
            1101,
            100));
}

void test_power_status_freshness_handles_uint32_wraparound()
{
    OdescPowerStatus status{
        .received = true,
        .lastUpdateMs = 0xFFFFFFF0,
        .busVoltage = 24.0f
    };

    // 0xFFFFFFF0 -> 0x00000010 = 32 ms
    TEST_ASSERT_TRUE(
        isPowerStatusFresh(
            status,
            0x00000010,
            100));

    // 0xFFFFFFF0 -> 0x00000060 = 112 ms
    TEST_ASSERT_FALSE(
        isPowerStatusFresh(
            status,
            0x00000060,
            100));
}


void test_torque_safety_clamp()
{
    FakeCanBus canBus;
    OdescMotorController motorController(
        canBus, kLeftAxis, kRightAxis, 200);

    // Simulate both axes in CLOSED_LOOP_CONTROL.
    for (uint8_t nodeId = 1; nodeId <= 2; ++nodeId)
    {
        CanFrame frame{};
        frame.id = OdescCanProtocol::makeCanId(
            nodeId, OdescCanProtocol::kHeartbeat);
        frame.length = 8;
        frame.data[4] =
            OdescCanProtocol::kAxisStateClosedLoopControl;

        canBus.rxFrames[canBus.rxFrameCount++] = frame;
    }

    motorController.update(100);

    motorController.apply({true, 7.0f, -8.0f});

    TEST_ASSERT_EQUAL(2, canBus.frameCount);

    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f, 5.0f,
        OdescCanProtocol::readFloat32LE(
            canBus.frames[0].data));

    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f, -5.0f,
        OdescCanProtocol::readFloat32LE(
            canBus.frames[1].data));

    TEST_ASSERT_TRUE(
        motorController.lastApplyResult().torqueClamped);

    TEST_ASSERT_FALSE(
        motorController.lastApplyResult().invalidTorque);
}

void test_non_finite_torque_rejected()
{
    FakeCanBus canBus;
    OdescMotorController motorController(
        canBus, kLeftAxis, kRightAxis, 200);

    // Simulate both axes in CLOSED_LOOP_CONTROL.
    for (uint8_t nodeId = 1; nodeId <= 2; ++nodeId)
    {
        CanFrame frame{};
        frame.id = OdescCanProtocol::makeCanId(
            nodeId, OdescCanProtocol::kHeartbeat);
        frame.length = 8;
        frame.data[4] =
            OdescCanProtocol::kAxisStateClosedLoopControl;

        canBus.rxFrames[canBus.rxFrameCount++] = frame;
    }

    motorController.update(100);

    const float nan =
        std::numeric_limits<float>::quiet_NaN();

    motorController.apply({true, nan, 2.0f});

    TEST_ASSERT_TRUE(
        motorController.lastApplyResult().invalidTorque);

    // No invalid CAN torque command must be transmitted.
    TEST_ASSERT_EQUAL(0, canBus.frameCount);
}

void test_update_receives_iq_from_both_axes()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    CanFrame leftFrame{
        .id = 0x34,
        .data = {},
        .length = 8
    };

    OdescCanProtocol::writeFloat32LE(
        leftFrame.data,
        5.0f);

    OdescCanProtocol::writeFloat32LE(
        leftFrame.data + 4,
        4.5f);

    canBus.rxFrames[0] = leftFrame;
    canBus.rxFrameCount = 1;

    motorController.update(1000);

    const OdescMotorStatus& status =
        motorController.status();

    TEST_ASSERT_TRUE(status.left.iq.received);
    TEST_ASSERT_FALSE(status.right.iq.received);

    TEST_ASSERT_EQUAL_UINT32(
        1000,
        status.left.iq.lastUpdateMs);

    CanFrame rightFrame{
        .id = 0x54,
        .data = {},
        .length = 8
    };

    OdescCanProtocol::writeFloat32LE(
        rightFrame.data,
        -3.0f);

    OdescCanProtocol::writeFloat32LE(
        rightFrame.data + 4,
        -2.5f);

    canBus.rxFrames[1] = rightFrame;
    canBus.rxFrameCount = 2;

    motorController.update(1050);

    TEST_ASSERT_TRUE(status.right.iq.received);

    TEST_ASSERT_EQUAL_UINT32(
        1000,
        status.left.iq.lastUpdateMs);

    TEST_ASSERT_EQUAL_UINT32(
        1050,
        status.right.iq.lastUpdateMs);

    TEST_ASSERT_FLOAT_WITHIN(
        0.001f,
        5.0f,
        status.left.iq.setpoint);

    TEST_ASSERT_FLOAT_WITHIN(
        0.001f,
        4.5f,
        status.left.iq.measured);

    TEST_ASSERT_FLOAT_WITHIN(
        0.001f,
        -3.0f,
        status.right.iq.setpoint);

    TEST_ASSERT_FLOAT_WITHIN(
        0.001f,
        -2.5f,
        status.right.iq.measured);
}

void test_iq_status_freshness()
{
    OdescIqStatus status{};

    // Never received.
    TEST_ASSERT_FALSE(
        isIqStatusFresh(
            status,
            1000,
            100));

    status.received = true;
    status.lastUpdateMs = 1000;

    TEST_ASSERT_TRUE(
        isIqStatusFresh(
            status,
            1050,
            100));

    // Exactly at timeout is still fresh.
    TEST_ASSERT_TRUE(
        isIqStatusFresh(
            status,
            1100,
            100));

    TEST_ASSERT_FALSE(
        isIqStatusFresh(
            status,
            1101,
            100));
}

void test_iq_status_freshness_handles_uint32_wraparound()
{
    OdescIqStatus status{
        .received = true,
        .lastUpdateMs = 0xFFFFFFF0,
        .setpoint = 5.0f,
        .measured = 4.5f
    };

    // Elapsed time: 32 ms.
    TEST_ASSERT_TRUE(
        isIqStatusFresh(
            status,
            0x00000010,
            100));

    // Elapsed time: 112 ms.
    TEST_ASSERT_FALSE(
        isIqStatusFresh(
            status,
            0x00000060,
            100));
}

void test_telemetry_scheduler_integration()
{
    FakeCanBus canBus;

    OdescMotorController motorController(
        canBus,
        kLeftAxis,
        kRightAxis,
        200);

    // RX processing must not trigger telemetry requests.
    motorController.update(1000);

    TEST_ASSERT_EQUAL(0, canBus.frameCount);

    // Left encoder request.
    motorController.updateTelemetry(1000);

    TEST_ASSERT_EQUAL(1, canBus.frameCount);
    TEST_ASSERT_EQUAL_HEX32(0x29, canBus.frames[0].id);

    // No request due.
    motorController.updateTelemetry(1001);

    TEST_ASSERT_EQUAL(1, canBus.frameCount);

    // Left Iq request.
    motorController.updateTelemetry(1002);

    TEST_ASSERT_EQUAL(2, canBus.frameCount);
    TEST_ASSERT_EQUAL_HEX32(0x34, canBus.frames[1].id);

    // Right encoder request.
    motorController.updateTelemetry(1005);

    TEST_ASSERT_EQUAL(3, canBus.frameCount);
    TEST_ASSERT_EQUAL_HEX32(0x49, canBus.frames[2].id);

    // Bus voltage request.
    motorController.updateTelemetry(1008);

    TEST_ASSERT_EQUAL(4, canBus.frameCount);
    TEST_ASSERT_EQUAL_HEX32(0x37, canBus.frames[3].id);

    // All telemetry requests must be RTR frames.
    for (int i = 0; i < canBus.frameCount; ++i)
    {
        TEST_ASSERT_TRUE(canBus.frames[i].remote);
        TEST_ASSERT_EQUAL(8, canBus.frames[i].length);
    }

    // Verify exposed scheduler statistics.
    for (uint8_t i = 0;
         i < static_cast<uint8_t>(
             OdescTelemetryRequest::COUNT);
         ++i)
    {
        const auto request =
            static_cast<OdescTelemetryRequest>(i);

        const auto& stats =
            motorController.telemetryStats(request);

        const uint32_t expectedQueued =
            request == OdescTelemetryRequest::RIGHT_IQ
                ? 0u
                : 1u;

        TEST_ASSERT_EQUAL_UINT32(
            expectedQueued,
            stats.requestsQueued);

        TEST_ASSERT_EQUAL_UINT32(0, stats.sendFailures);
        TEST_ASSERT_EQUAL_UINT32(0, stats.retryAttempts);
        TEST_ASSERT_EQUAL_UINT32(0, stats.retrySuccesses);
        TEST_ASSERT_EQUAL_UINT32(0, stats.droppedRequests);
        TEST_ASSERT_EQUAL_UINT32(0, stats.skippedSlots);
    }

    // RX processing remains independent of scheduling,
    // even when a new telemetry slot is due.
    motorController.update(1010);

    TEST_ASSERT_EQUAL(4, canBus.frameCount);
}

namespace
{
void queueClosedLoopHeartbeat(FakeCanBus& canBus, uint8_t nodeId)
{
    CanFrame frame{};
    frame.id = OdescCanProtocol::makeCanId(
        nodeId, OdescCanProtocol::kHeartbeat);
    frame.length = 8;
    frame.data[4] = OdescCanProtocol::kAxisStateClosedLoopControl;
    canBus.rxFrames[canBus.rxFrameCount++] = frame;
}

void queueFloatPair(
    FakeCanBus& canBus,
    uint8_t nodeId,
    uint8_t commandId,
    float first,
    float second)
{
    CanFrame frame{};
    frame.id = OdescCanProtocol::makeCanId(nodeId, commandId);
    frame.length = 8;
    OdescCanProtocol::writeFloat32LE(frame.data, first);
    OdescCanProtocol::writeFloat32LE(frame.data + 4, second);
    canBus.rxFrames[canBus.rxFrameCount++] = frame;
}

void assertTorqueFrame(const CanFrame& frame, uint8_t nodeId, float torque)
{
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(nodeId, OdescCanProtocol::kSetInputTorque),
        frame.id);
    TEST_ASSERT_EQUAL(4, frame.length);
    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f, torque, OdescCanProtocol::readFloat32LE(frame.data));
}

void verifyAxisMapping(
    OdescAxisMapping leftAxis,
    OdescAxisMapping rightAxis,
    float expectedLeftSign,
    float expectedRightSign)
{
    FakeCanBus canBus;
    OdescMotorController motorController(canBus, leftAxis, rightAxis, 200);

    queueClosedLoopHeartbeat(canBus, leftAxis.nodeId);
    queueClosedLoopHeartbeat(canBus, rightAxis.nodeId);
    queueFloatPair(canBus, leftAxis.nodeId,
        OdescCanProtocol::kGetEncoderEstimates, 0.0f, expectedLeftSign * 2.0f);
    queueFloatPair(canBus, rightAxis.nodeId,
        OdescCanProtocol::kGetEncoderEstimates, 0.0f, expectedRightSign * 3.0f);

    motorController.update(100);

    constexpr float kTwoPi = 2.0f * 3.14159265358979323846f;
    TEST_ASSERT_TRUE(motorController.wheelSpeedsFresh(100, 30));
    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f, 2.0f * kTwoPi, motorController.leftWheelSpeedRadS());
    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f, 3.0f * kTwoPi, motorController.rightWheelSpeedRadS());

    // Forward command: each axis receives its independently mapped sign.
    motorController.apply({true, 1.0f, 2.0f});
    TEST_ASSERT_EQUAL(2, canBus.frameCount);
    assertTorqueFrame(canBus.frames[0], leftAxis.nodeId, expectedLeftSign);
    assertTorqueFrame(canBus.frames[1], rightAxis.nodeId, expectedRightSign * 2.0f);

    // Reverse command and feedback.
    canBus.frameCount = 0;
    canBus.rxFrameCount = 0;
    canBus.rxFrameIndex = 0;
    queueFloatPair(canBus, leftAxis.nodeId,
        OdescCanProtocol::kGetEncoderEstimates, 0.0f, -expectedLeftSign * 2.0f);
    queueFloatPair(canBus, rightAxis.nodeId,
        OdescCanProtocol::kGetEncoderEstimates, 0.0f, -expectedRightSign * 3.0f);
    motorController.update(110);

    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f, -2.0f * kTwoPi, motorController.leftWheelSpeedRadS());
    TEST_ASSERT_FLOAT_WITHIN(
        0.0001f, -3.0f * kTwoPi, motorController.rightWheelSpeedRadS());

    motorController.apply({true, -1.0f, -2.0f});
    TEST_ASSERT_EQUAL(2, canBus.frameCount);
    assertTorqueFrame(canBus.frames[0], leftAxis.nodeId, -expectedLeftSign);
    assertTorqueFrame(canBus.frames[1], rightAxis.nodeId, -expectedRightSign * 2.0f);

    // Clamping still takes place in robot coordinates before conversion.
    canBus.frameCount = 0;
    motorController.apply({true, 7.0f, -8.0f});
    TEST_ASSERT_EQUAL(2, canBus.frameCount);
    TEST_ASSERT_TRUE(motorController.lastApplyResult().torqueClamped);
    assertTorqueFrame(canBus.frames[0], leftAxis.nodeId, expectedLeftSign * 5.0f);
    assertTorqueFrame(canBus.frames[1], rightAxis.nodeId, -expectedRightSign * 5.0f);
}
}

void test_tari_axis_mapping_commands_and_feedback()
{
    verifyAxisMapping(kInvertedLeft, kNormalRight, -1.0f, 1.0f);
}

void test_right_axis_can_also_be_inverted()
{
    verifyAxisMapping(
        {1, OdescAxisDirection::Normal},
        {2, OdescAxisDirection::Inverted},
        1.0f,
        -1.0f);
}

void test_inverted_axis_preserves_raw_iq()
{
    FakeCanBus canBus;
    OdescMotorController motorController(
        canBus, kInvertedLeft, kNormalRight, 200);

    queueFloatPair(canBus, 0, OdescCanProtocol::kGetIq, -0.6f, -0.5f);
    queueFloatPair(canBus, 1, OdescCanProtocol::kGetIq, 0.7f, 0.8f);
    motorController.update(100);

    const auto& status = motorController.status();
    TEST_ASSERT_TRUE(status.left.iq.received);
    TEST_ASSERT_TRUE(status.right.iq.received);
    TEST_ASSERT_FLOAT_WITHIN(0.0001f, -0.6f, status.left.iq.setpoint);
    TEST_ASSERT_FLOAT_WITHIN(0.0001f, -0.5f, status.left.iq.measured);
    TEST_ASSERT_FLOAT_WITHIN(0.0001f, 0.7f, status.right.iq.setpoint);
    TEST_ASSERT_FLOAT_WITHIN(0.0001f, 0.8f, status.right.iq.measured);
}

void test_inverted_axis_preserves_zero_torque_and_idle()
{
    FakeCanBus canBus;
    OdescMotorController motorController(
        canBus, kInvertedLeft, kNormalRight, 200);

    // Until both axes confirm closed loop, torque remains exactly zero.
    motorController.apply({true, 1.0f, 2.0f});
    TEST_ASSERT_EQUAL(4, canBus.frameCount);
    assertTorqueFrame(canBus.frames[2], 0, 0.0f);
    assertTorqueFrame(canBus.frames[3], 1, 0.0f);

    queueClosedLoopHeartbeat(canBus, 0);
    queueClosedLoopHeartbeat(canBus, 1);
    motorController.update(100);
    canBus.frameCount = 0;

    // The mapped zero also has a canonical positive-zero wire encoding.
    motorController.apply({true, 0.0f, 0.0f});
    TEST_ASSERT_EQUAL(2, canBus.frameCount);
    TEST_ASSERT_EQUAL_HEX32(0, OdescCanProtocol::readUint32LE(canBus.frames[0].data));
    TEST_ASSERT_EQUAL_HEX32(0, OdescCanProtocol::readUint32LE(canBus.frames[1].data));

    canBus.frameCount = 0;
    motorController.apply({false, 1.0f, 2.0f});
    TEST_ASSERT_EQUAL(2, canBus.frameCount);
    motorController.update(101);
    motorController.apply({});
    TEST_ASSERT_EQUAL(4, canBus.frameCount);
    assertTorqueFrame(canBus.frames[0], 0, 0.0f);
    assertTorqueFrame(canBus.frames[1], 1, 0.0f);
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(0, OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[2].id);
    TEST_ASSERT_EQUAL_HEX32(
        OdescCanProtocol::makeCanId(1, OdescCanProtocol::kSetAxisRequestedState),
        canBus.frames[3].id);
    TEST_ASSERT_EQUAL_UINT32(
        OdescCanProtocol::kAxisStateIdle,
        OdescCanProtocol::readUint32LE(canBus.frames[2].data));
    TEST_ASSERT_EQUAL_UINT32(
        OdescCanProtocol::kAxisStateIdle,
        OdescCanProtocol::readUint32LE(canBus.frames[3].data));
}

namespace
{
void assertAttemptFrame(const CanFrame& frame, uint32_t id, uint32_t payload)
{
    TEST_ASSERT_EQUAL_HEX32(id, frame.id);
    TEST_ASSERT_FALSE(frame.remote);
    TEST_ASSERT_EQUAL_UINT(4, frame.length);
    TEST_ASSERT_EQUAL_HEX32(payload, OdescCanProtocol::readUint32LE(frame.data));
}

void assertRequests(const OdescAxisRequests& requests, uint32_t state, uint32_t stateMs,
    TxAttemptResult stateTx, float torque, uint32_t torqueMs, TxAttemptResult torqueTx)
{
    TEST_ASSERT_EQUAL_UINT32(state, requests.lastRequestedState);
    TEST_ASSERT_EQUAL_UINT32(stateMs, requests.stateAttemptMs);
    TEST_ASSERT_EQUAL(stateTx, requests.stateTx);
    TEST_ASSERT_EQUAL_FLOAT(torque, requests.lastRequestedTorqueNm);
    TEST_ASSERT_EQUAL_UINT32(torqueMs, requests.torqueAttemptMs);
    TEST_ASSERT_EQUAL(torqueTx, requests.torqueTx);
}

void queueIdle(FakeCanBus& bus, uint8_t node)
{
    queueClosedLoopHeartbeat(bus, node);
    bus.rxFrames[bus.rxFrameCount - 1].data[4] = OdescCanProtocol::kAxisStateIdle;
}

void test_disable_retries_right_idle_after_fourth_enqueue_failure()
{
    FakeCanBus bus;
    OdescMotorController driver(bus, kInvertedLeft, kNormalRight, 200);
    driver.update(415100);
    driver.apply({true, 0, 0});
    queueClosedLoopHeartbeat(bus, 0);
    queueClosedLoopHeartbeat(bus, 1);
    driver.update(415203);
    driver.apply({true, 1, 1});

    // Bench failure: both zero torques and LEFT IDLE fit, RIGHT IDLE fails.
    bus.frameCount = 0;
    bus.failureMask = 1u << 3;
    driver.update(415204);
    driver.apply({});
    driver.update(415205);
    driver.apply({});
    TEST_ASSERT_EQUAL(4, bus.frameCount);
    assertAttemptFrame(bus.frames[0], 0x00e, 0);
    assertAttemptFrame(bus.frames[1], 0x02e, 0);
    assertAttemptFrame(bus.frames[2], 0x007, 1);
    assertAttemptFrame(bus.frames[3], 0x027, 1);
    TEST_ASSERT_EQUAL(TxAttemptResult::QUEUED, driver.leftRequests().stateTx);
    TEST_ASSERT_EQUAL(TxAttemptResult::ENQUEUE_FAILED, driver.rightRequests().stateTx);

    queueIdle(bus, 0);
    queueClosedLoopHeartbeat(bus, 1);
    driver.update(415214);
    driver.apply({});
    TEST_ASSERT_EQUAL(4, bus.frameCount);
    driver.update(415215);
    driver.apply({});
    TEST_ASSERT_EQUAL(5, bus.frameCount);
    assertAttemptFrame(bus.frames[4], 0x027, 1);
    assertRequests(driver.rightRequests(), 1, 415215, TxAttemptResult::QUEUED,
        0, 415204, TxAttemptResult::QUEUED);

    // Enqueue is not confirmation. A still-active RIGHT must be retried alone.
    driver.update(415314);
    driver.apply({});
    TEST_ASSERT_EQUAL(5, bus.frameCount);
    driver.update(415315);
    driver.apply({});
    TEST_ASSERT_EQUAL(6, bus.frameCount);
    assertAttemptFrame(bus.frames[5], 0x027, 1);
    queueIdle(bus, 1);
    driver.update(415316);
    driver.apply({});
    queueIdle(bus, 0);
    queueIdle(bus, 1);
    driver.update(415416);
    driver.apply({});
    TEST_ASSERT_EQUAL(6, bus.frameCount);
}

void test_boot_and_stale_feedback_reconcile_each_axis()
{
    FakeCanBus bus;
    OdescMotorController driver(bus, kInvertedLeft, kNormalRight, 200);
    queueIdle(bus, 0);
    queueClosedLoopHeartbeat(bus, 1);
    driver.update(0);
    driver.apply({});
    TEST_ASSERT_EQUAL(1, bus.frameCount);
    assertAttemptFrame(bus.frames[0], 0x027, 1);
    queueIdle(bus, 1);
    driver.update(100);
    driver.apply({});
    driver.update(200);
    driver.apply({});
    TEST_ASSERT_EQUAL(1, bus.frameCount);
    driver.update(201);
    driver.apply({});
    TEST_ASSERT_EQUAL(2, bus.frameCount);
    assertAttemptFrame(bus.frames[1], 0x007, 1);
    queueIdle(bus, 0);
    queueClosedLoopHeartbeat(bus, 1);
    driver.update(202);
    driver.apply({});
    TEST_ASSERT_EQUAL(3, bus.frameCount);
    assertAttemptFrame(bus.frames[2], 0x027, 1);
}

void test_old_idle_cannot_confirm_and_early_enable_is_not_replayed()
{
    FakeCanBus bus;
    OdescMotorController driver(bus, kInvertedLeft, kNormalRight, 200);
    queueIdle(bus, 0);
    queueIdle(bus, 1);
    driver.update(0);
    driver.apply({});
    TEST_ASSERT_EQUAL(0, bus.frameCount);
    driver.apply({true, 1, 1});
    bus.frameCount = 0;
    driver.update(1);
    driver.apply({});
    driver.update(2);
    driver.apply({true, 1, 1});
    TEST_ASSERT_EQUAL(4, bus.frameCount);
    assertAttemptFrame(bus.frames[2], 0x007, 1);
    assertAttemptFrame(bus.frames[3], 0x027, 1);
    queueIdle(bus, 0);
    driver.update(2); // Same millisecond as IDLE attempt.
    driver.apply({true, 1, 1});
    driver.update(102);
    driver.apply({true, 1, 1});
    TEST_ASSERT_EQUAL(6, bus.frameCount);
    assertAttemptFrame(bus.frames[4], 0x007, 1);
    assertAttemptFrame(bus.frames[5], 0x027, 1);
    queueIdle(bus, 0);
    queueIdle(bus, 1);
    driver.update(103);
    driver.apply({true, 1, 1});
    driver.update(104);
    driver.apply({true, 1, 1});
    TEST_ASSERT_EQUAL(6, bus.frameCount);
    driver.apply({});
    bus.frameCount = 0;
    driver.update(105);
    driver.apply({true, 1, 1});
    TEST_ASSERT_EQUAL(4, bus.frameCount);
    assertAttemptFrame(bus.frames[0], 0x007, 8);
    assertAttemptFrame(bus.frames[1], 0x027, 8);
}

void test_unconfirmed_idle_retries_across_rollover()
{
    FakeCanBus bus;
    OdescMotorController driver(bus, kInvertedLeft, kNormalRight, 200);
    bus.failureMask = 0xff;
    driver.update(UINT32_MAX - 4);
    driver.apply({});
    driver.update(4);
    driver.apply({});
    TEST_ASSERT_EQUAL(2, bus.frameCount);
    driver.update(5);
    driver.apply({});
    driver.apply({});
    TEST_ASSERT_EQUAL(4, bus.frameCount);
    bus.failureMask = 0;
    driver.update(15);
    driver.apply({});
    TEST_ASSERT_EQUAL(6, bus.frameCount);
    driver.update(114);
    driver.apply({});
    TEST_ASSERT_EQUAL(6, bus.frameCount);
    driver.update(115);
    driver.apply({});
    TEST_ASSERT_EQUAL(8, bus.frameCount);
}

void test_boot_unknown_and_active_axes_do_not_accept_held_enable_across_wrap()
{
    FakeCanBus bus;
    OdescMotorController driver(bus, kInvertedLeft, kNormalRight, 200);
    queueClosedLoopHeartbeat(bus, 0);
    queueClosedLoopHeartbeat(bus, 1);
    bus.rxFrames[1].data[4] = 255;
    driver.update(UINT32_MAX - 49);
    driver.apply({});
    TEST_ASSERT_EQUAL(2, bus.frameCount);
    assertAttemptFrame(bus.frames[0], 0x007, 1);
    assertAttemptFrame(bus.frames[1], 0x027, 1);

    queueIdle(bus, 1);
    driver.update(49); // 99 ms since both IDLE requests.
    driver.apply({true, 1, 1});
    TEST_ASSERT_EQUAL(2, bus.frameCount);
    driver.update(50);
    driver.apply({true, 1, 1});
    TEST_ASSERT_EQUAL(3, bus.frameCount);
    assertAttemptFrame(bus.frames[2], 0x007, 1);

    queueIdle(bus, 0);
    driver.update(51);
    driver.apply({true, 1, 1});
    driver.update(151);
    driver.apply({true, 1, 1});
    TEST_ASSERT_EQUAL(3, bus.frameCount);
}

void test_enable_and_disable_trace_for_every_enqueue_outcome()
{
    // All combinations of failures across four enable and four disable frames.
    for (unsigned mask = 0; mask < 256; ++mask)
    {
        FakeCanBus bus;
        bus.failureMask = static_cast<uint8_t>(mask);
        OdescMotorController driver(bus, kInvertedLeft, kNormalRight, 200);
        const auto result = [mask](unsigned index) {
            return mask & (1u << index) ? TxAttemptResult::ENQUEUE_FAILED : TxAttemptResult::QUEUED;
        };

        driver.update(10);
        driver.apply({true, 2.0f, -3.0f});
        TEST_ASSERT_EQUAL(4, bus.frameCount);
        assertAttemptFrame(bus.frames[0], 0x007, 8);
        assertAttemptFrame(bus.frames[1], 0x027, 8);
        assertAttemptFrame(bus.frames[2], 0x00e, 0);
        assertAttemptFrame(bus.frames[3], 0x02e, 0);
        assertRequests(driver.leftRequests(), 8, 10, result(0), 0.0f, 10, result(2));
        assertRequests(driver.rightRequests(), 8, 10, result(1), 0.0f, 10, result(3));

        driver.update(11);
        driver.apply({false, 1.0f, 2.0f});
        TEST_ASSERT_EQUAL(6, bus.frameCount);
        driver.update(12);
        driver.apply({});
        TEST_ASSERT_EQUAL(8, bus.frameCount);
        assertAttemptFrame(bus.frames[4], 0x00e, 0);
        assertAttemptFrame(bus.frames[5], 0x02e, 0);
        assertAttemptFrame(bus.frames[6], 0x007, 1);
        assertAttemptFrame(bus.frames[7], 0x027, 1);

        assertRequests(driver.leftRequests(), 1, 12, result(6), 0.0f, 11, result(4));
        assertRequests(driver.rightRequests(), 1, 12, result(7), 0.0f, 11, result(5));
        bus.frameCount = 0;
        bus.failureMask = 0;
        driver.update(21);
        driver.apply({});
        TEST_ASSERT_EQUAL(0, bus.frameCount);
        driver.update(22);
        driver.apply({});
        int count = 0;
        if (mask & 64) { assertAttemptFrame(bus.frames[count], 0x007, 1); ++count; }
        if (mask & 128) { assertAttemptFrame(bus.frames[count], 0x027, 1); ++count; }
        TEST_ASSERT_EQUAL(count, bus.frameCount);
    }
}

void test_failed_request_keeps_retry_deadline_and_independent_timestamps()
{
    FakeCanBus bus;
    OdescMotorController driver(bus, kInvertedLeft, kNormalRight, 200);
    constexpr uint32_t first = UINT32_MAX - 49;
    driver.update(first);
    bus.failureMask = 1;
    driver.apply({true, 1.0f, 2.0f});

    bus.frameCount = 0;
    bus.failureMask = 2;
    driver.update(49); // 99 ms since the state request, across wrap.
    driver.apply({true, 1.0f, 2.0f});
    TEST_ASSERT_EQUAL(2, bus.frameCount);
    assertAttemptFrame(bus.frames[0], 0x00e, 0);
    assertAttemptFrame(bus.frames[1], 0x02e, 0);
    assertRequests(driver.leftRequests(), 8, first, TxAttemptResult::ENQUEUE_FAILED,
        0.0f, 49, TxAttemptResult::QUEUED);
    assertRequests(driver.rightRequests(), 8, first, TxAttemptResult::QUEUED,
        0.0f, 49, TxAttemptResult::ENQUEUE_FAILED);

    bus.frameCount = 0;
    driver.update(50);
    driver.apply({true, 1.0f, 2.0f});
    TEST_ASSERT_EQUAL(4, bus.frameCount);
    assertAttemptFrame(bus.frames[0], 0x007, 8);
    assertAttemptFrame(bus.frames[1], 0x027, 8);
    assertAttemptFrame(bus.frames[2], 0x00e, 0);
    assertAttemptFrame(bus.frames[3], 0x02e, 0);
    assertRequests(driver.leftRequests(), 8, 50, TxAttemptResult::QUEUED,
        0.0f, 50, TxAttemptResult::QUEUED);
    assertRequests(driver.rightRequests(), 8, 50, TxAttemptResult::ENQUEUE_FAILED,
        0.0f, 50, TxAttemptResult::QUEUED);
}

void test_native_torque_matches_wire_after_clamp_and_rejection_preserves_history()
{
    FakeCanBus bus;
    OdescMotorController driver(bus, kInvertedLeft, kNormalRight, 200);
    constexpr auto none = TxAttemptResult::NOT_ATTEMPTED;
    assertRequests(driver.leftRequests(), 0, 0, none, 0.0f, 0, none);
    assertRequests(driver.rightRequests(), 0, 0, none, 0.0f, 0, none);

    queueClosedLoopHeartbeat(bus, 0);
    queueClosedLoopHeartbeat(bus, 1);
    driver.update(0);
    bus.failureMask = 1;
    driver.apply({true, 8.0f, -2.25f});
    TEST_ASSERT_TRUE(driver.lastApplyResult().torqueClamped);
    TEST_ASSERT_EQUAL(2, bus.frameCount);
    assertAttemptFrame(bus.frames[0], 0x00e, 0xc0a00000); // -5 Nm
    assertAttemptFrame(bus.frames[1], 0x02e, 0xc0100000); // -2.25 Nm
    assertRequests(driver.leftRequests(), 0, 0, none, -5.0f, 0, TxAttemptResult::ENQUEUE_FAILED);
    assertRequests(driver.rightRequests(), 0, 0, none, -2.25f, 0, TxAttemptResult::QUEUED);

    bus.failureMask = 1u << 3;
    driver.update(7);
    driver.apply({true, -1.5f, 9.0f});
    TEST_ASSERT_EQUAL(4, bus.frameCount);
    assertAttemptFrame(bus.frames[2], 0x00e, 0x3fc00000); // +1.5 Nm
    assertAttemptFrame(bus.frames[3], 0x02e, 0x40a00000); // +5 Nm
    driver.update(8);
    driver.apply({true, 0.0f, std::numeric_limits<float>::quiet_NaN()});
    TEST_ASSERT_TRUE(driver.lastApplyResult().invalidTorque);
    // No CLOSED_LOOP request was needed, but disable still has to disarm both.
    driver.update(9);
    driver.apply({});
    TEST_ASSERT_EQUAL(6, bus.frameCount);
    driver.update(10);
    driver.apply({});
    TEST_ASSERT_EQUAL(8, bus.frameCount);
    assertRequests(driver.leftRequests(), 1, 10, TxAttemptResult::QUEUED, 0, 9, TxAttemptResult::QUEUED);
    assertRequests(driver.rightRequests(), 1, 10, TxAttemptResult::QUEUED, 0, 9, TxAttemptResult::QUEUED);
}
}

int main()
{
    UNITY_BEGIN();

    RUN_TEST(test_boot_and_stale_feedback_reconcile_each_axis);
    RUN_TEST(test_old_idle_cannot_confirm_and_early_enable_is_not_replayed);
    RUN_TEST(test_unconfirmed_idle_retries_across_rollover);
    RUN_TEST(test_boot_unknown_and_active_axes_do_not_accept_held_enable_across_wrap);
    RUN_TEST(test_disable_retries_right_idle_after_fourth_enqueue_failure);
    RUN_TEST(test_enable_and_disable_trace_for_every_enqueue_outcome);
    RUN_TEST(test_failed_request_keeps_retry_deadline_and_independent_timestamps);
    RUN_TEST(test_native_torque_matches_wire_after_clamp_and_rejection_preserves_history);
    RUN_TEST(test_disabled_boot_without_heartbeats_requests_idle);
    RUN_TEST(test_enabling_drive_requests_closed_loop_and_sends_zero_torque);
    RUN_TEST(test_disable_splits_zero_and_idle_across_ticks);
    RUN_TEST(test_enabled_drive_sends_only_torque_on_subsequent_updates);
    RUN_TEST(test_update_receives_left_heartbeat);
    RUN_TEST(test_update_receives_both_heartbeats);
    RUN_TEST(test_heartbeat_freshness);
    RUN_TEST(test_heartbeat_never_received_is_not_fresh);
    RUN_TEST(test_heartbeat_freshness_handles_uint32_wraparound);
    RUN_TEST(test_axis_health);
    RUN_TEST(test_motor_health);
    RUN_TEST(test_update_receives_encoder_estimates);
    RUN_TEST(test_update_receives_bus_voltage);
    RUN_TEST(test_wheel_speed_freshness);
    RUN_TEST(test_wheel_speed_freshness_handles_uint32_wraparound);
    RUN_TEST(test_closed_loop_confirmed_sends_requested_torque);
    RUN_TEST(test_lost_closed_loop_sends_zero_torque_and_retries_enable);
    RUN_TEST(test_stale_heartbeat_disables_requested_torque);
    RUN_TEST(test_axis_error_disables_requested_torque);
    RUN_TEST(test_power_status_freshness);
    RUN_TEST(test_power_status_freshness_handles_uint32_wraparound);
    RUN_TEST(test_torque_safety_clamp);
    RUN_TEST(test_non_finite_torque_rejected);
    RUN_TEST(test_update_receives_iq_from_both_axes);
    RUN_TEST(test_iq_status_freshness);
    RUN_TEST(test_iq_status_freshness_handles_uint32_wraparound);
    RUN_TEST(test_telemetry_scheduler_integration);
    RUN_TEST(test_tari_axis_mapping_commands_and_feedback);
    RUN_TEST(test_right_axis_can_also_be_inverted);
    RUN_TEST(test_inverted_axis_preserves_raw_iq);
    RUN_TEST(test_inverted_axis_preserves_zero_torque_and_idle);

    return UNITY_END();
}
