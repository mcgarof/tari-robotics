#include <unity.h>

#include <deque>
#include <limits>
#include "observability/MotorStatusPublisher.h"

namespace
{
struct Bus : CanBus
{
    std::deque<CanFrame> rx;
    unsigned sends = 0;
    unsigned receives = 0;
    uint32_t rejectedId = UINT32_MAX;

    bool send(const CanFrame& frame) override
    {
        ++sends;
        return frame.id != rejectedId;
    }

    bool receive(CanFrame& frame) override
    {
        ++receives;
        if (rx.empty()) return false;
        frame = rx.front();
        rx.pop_front();
        return true;
    }

    void heartbeat(uint8_t node, uint8_t state, uint32_t error = 0)
    {
        CanFrame frame{};
        frame.id = OdescCanProtocol::makeCanId(node, OdescCanProtocol::kHeartbeat);
        frame.length = 8;
        OdescCanProtocol::writeUint32LE(frame.data, error);
        frame.data[4] = state;
        rx.push_back(frame);
    }

    void floats(uint8_t node, uint8_t type, float first, float second = 0)
    {
        CanFrame frame{};
        frame.id = OdescCanProtocol::makeCanId(node, type);
        frame.length = 8;
        OdescCanProtocol::writeFloat32LE(frame.data, first);
        OdescCanProtocol::writeFloat32LE(frame.data + 4, second);
        rx.push_back(frame);
    }
};

struct Fixture
{
    Bus bus;
    OdescMotorController driver{bus, {3, OdescAxisDirection::Inverted},
        {7, OdescAxisDirection::Normal}, 200};
    RobotStatusSnapshot cycle{};

    MotorStatusSnapshot capture(uint32_t now) const
    {
        return captureMotorStatus(now, driver, cycle, 30);
    }
};

void test_unavailable_before_first_cycle_and_no_bus_access()
{
    Fixture f;
    const auto s = f.capture(4000);
    TEST_ASSERT_FALSE(s.drive.applyValid);
    TEST_ASSERT_EQUAL_UINT32(0, s.drive.applyAgeMs);
    TEST_ASSERT_FALSE(s.drive.driveEnableRequested);
    TEST_ASSERT_FALSE(s.drive.closedLoopConfirmed);
    TEST_ASSERT_FALSE(s.drive.busVoltageReceived);
    TEST_ASSERT_FALSE(s.drive.busVoltageFresh);
    TEST_ASSERT_EQUAL_UINT32(0, s.drive.busVoltageAgeMs);
    TEST_ASSERT_EQUAL_INT32(5000, s.drive.driverTorqueLimit);
    TEST_ASSERT_EQUAL_UINT8(3, s.left.nodeId);
    TEST_ASSERT_EQUAL_UINT8(7, s.right.nodeId);
    for (const auto* axis : {&s.left, &s.right})
    {
        TEST_ASSERT_EQUAL_UINT8(1, axis->axisHealth);
        TEST_ASSERT_FALSE(axis->heartbeatReceived || axis->heartbeatFresh);
        TEST_ASSERT_FALSE(axis->encoderReceived || axis->encoderFresh);
        TEST_ASSERT_FALSE(axis->iqReceived || axis->iqFresh);
        TEST_ASSERT_EQUAL_UINT32(0, axis->heartbeatAgeMs);
        TEST_ASSERT_EQUAL_UINT32(0, axis->encoderAgeMs);
        TEST_ASSERT_EQUAL_UINT32(0, axis->iqAgeMs);
        TEST_ASSERT_EQUAL_UINT8(0, axis->stateRequestTx);
        TEST_ASSERT_EQUAL_UINT8(0, axis->torqueRequestTx);
        TEST_ASSERT_EQUAL_UINT32(0, axis->stateRequestAgeMs);
        TEST_ASSERT_EQUAL_UINT32(0, axis->torqueRequestAgeMs);
    }
    TEST_ASSERT_EQUAL_UINT(0, f.bus.sends);
    TEST_ASSERT_EQUAL_UINT(0, f.bus.receives);
}

void test_distinct_drive_intent_attempts_and_observed_axes()
{
    Fixture f;
    f.driver.update(UINT32_MAX - 9);
    f.bus.rejectedId = OdescCanProtocol::makeCanId(3, OdescCanProtocol::kSetAxisRequestedState);
    f.driver.apply({true, 8.0f, 1.25f});
    f.cycle.valid = true;
    f.cycle.completedAtMs = UINT32_MAX - 9;
    f.cycle.driveEnableRequested = true;
    const auto waiting = f.capture(0);
    TEST_ASSERT_TRUE(waiting.drive.driveEnableRequested);
    TEST_ASSERT_FALSE(waiting.drive.closedLoopConfirmed);
    TEST_ASSERT_EQUAL_UINT32(10, waiting.drive.applyAgeMs);
    TEST_ASSERT_EQUAL_INT32(0, waiting.left.lastRequestedTorque);

    f.bus.heartbeat(3, 8);
    f.bus.heartbeat(7, 8);
    f.driver.update(1);
    f.bus.rejectedId = OdescCanProtocol::makeCanId(7, OdescCanProtocol::kSetInputTorque);
    f.driver.apply({true, 8.0f, 1.25f});
    f.cycle.completedAtMs = 1;
    const auto s = f.capture(4);
    TEST_ASSERT_TRUE(s.drive.closedLoopConfirmed);
    TEST_ASSERT_TRUE(s.drive.torqueClamped);
    TEST_ASSERT_EQUAL_UINT32(3, s.drive.applyAgeMs);
    TEST_ASSERT_EQUAL_UINT32(14, s.left.stateRequestAgeMs);
    TEST_ASSERT_EQUAL_UINT32(3, s.right.torqueRequestAgeMs);
    TEST_ASSERT_EQUAL_UINT8(8, s.left.lastRequestedState);
    TEST_ASSERT_EQUAL_UINT8(2, s.left.stateRequestTx);
    TEST_ASSERT_EQUAL_UINT8(1, s.right.stateRequestTx);
    TEST_ASSERT_EQUAL_UINT8(1, s.left.torqueRequestTx);
    TEST_ASSERT_EQUAL_UINT8(2, s.right.torqueRequestTx);
    TEST_ASSERT_EQUAL_INT32(-5000, s.left.lastRequestedTorque);
    TEST_ASSERT_EQUAL_INT32(1250, s.right.lastRequestedTorque);

    f.driver.update(5);
    f.driver.apply({true, NAN, 0.0f});
    f.cycle.completedAtMs = 5;
    const auto invalid = f.capture(6);
    TEST_ASSERT_TRUE(invalid.drive.invalidTorque);
    TEST_ASSERT_EQUAL_UINT32(5, invalid.left.torqueRequestAgeMs);
    TEST_ASSERT_EQUAL_INT32(-5000, invalid.left.lastRequestedTorque);

    f.driver.update(7);
    f.driver.apply({});
    f.driver.update(8);
    f.driver.apply({});
    f.cycle.driveEnableRequested = false;
    f.cycle.completedAtMs = 8;
    const auto stopping = f.capture(8);
    TEST_ASSERT_FALSE(stopping.drive.driveEnableRequested);
    TEST_ASSERT_TRUE(stopping.drive.closedLoopConfirmed);
    TEST_ASSERT_EQUAL_UINT8(1, stopping.left.lastRequestedState);
    TEST_ASSERT_EQUAL_INT32(0, stopping.right.lastRequestedTorque);
    TEST_ASSERT_EQUAL_UINT8(8, stopping.right.axisState);
    TEST_ASSERT_EQUAL_UINT(10, f.bus.sends);
}

void test_bench_snapshot_with_persistent_right_idle_enqueue_failure()
{
    Bus bus;
    OdescMotorController driver(bus, {0, OdescAxisDirection::Inverted},
        {1, OdescAxisDirection::Normal}, 200);
    driver.update(415100);
    driver.apply({true, 0, 0});
    bus.heartbeat(0, 8);
    bus.heartbeat(1, 8);
    driver.update(415203);
    driver.apply({true, 1, 1});

    // Replay the 19.320 s bench interval with a 100 ms heartbeat per axis.
    bus.sends = 0;
    bus.rejectedId = 0x027;
    for (uint32_t t = 415204; t <= 434524; ++t)
    {
        if (t % 100 == 52) bus.heartbeat(0, 1);
        if (t % 100 == 53) bus.heartbeat(1, 8);
        if (t == 434516) bus.floats(0, OdescCanProtocol::kGetEncoderEstimates, 0, 0);
        if (t == 434521) bus.floats(1, OdescCanProtocol::kGetEncoderEstimates, 0, 0);
        if (t == 434508) bus.floats(0, OdescCanProtocol::kGetIq, 0, 0.031f);
        if (t == 434483) bus.floats(1, OdescCanProtocol::kGetIq, 0, -0.056f);
        driver.update(t);
        driver.apply({});
    }
    // Two zero torques, one LEFT IDLE and 1932 RIGHT attempts. Only state
    // request ages differ from the original capture (both used to be 19320).
    TEST_ASSERT_EQUAL_UINT(1935, bus.sends);
    const auto snapshot = captureMotorStatus(434524, driver, {}, 30);
    char buffer[256]{};
    record_schema::serializeRecord(kMotorAxisStatusSchema, snapshot.left, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("A,1,434524,0,0,0,1,72,1,1,0,1,1,19319,0,1,19320,1,8,1,1,16,1,0,31\n", buffer);
    record_schema::serializeRecord(kMotorAxisStatusSchema, snapshot.right, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("A,1,434524,1,1,0,1,71,1,8,0,1,2,9,0,1,19320,1,3,1,1,41,1,0,-56\n", buffer);
}

void test_freshness_limits_and_stale_values_across_rollover()
{
    Fixture f;
    constexpr uint32_t t = UINT32_MAX - 20;
    f.bus.heartbeat(3, 8);
    f.bus.heartbeat(7, 8);
    f.bus.floats(3, OdescCanProtocol::kGetEncoderEstimates, 0, 1);
    f.bus.floats(3, OdescCanProtocol::kGetIq, 1.125f, -0.75f);
    f.bus.floats(3, OdescCanProtocol::kGetBusVoltage, 48.25f);
    f.driver.update(t);
    f.bus.floats(7, OdescCanProtocol::kGetEncoderEstimates, 0, 2);
    f.driver.update(t + 10);
    TEST_ASSERT_TRUE(f.capture(t + 30).left.encoderFresh);
    const auto split = f.capture(t + 31);
    TEST_ASSERT_TRUE(split.left.encoderReceived);
    TEST_ASSERT_FALSE(split.left.encoderFresh);
    TEST_ASSERT_TRUE(split.right.encoderFresh);
    TEST_ASSERT_EQUAL_UINT32(21, split.right.encoderAgeMs);
    TEST_ASSERT_FALSE(f.driver.wheelSpeedsFresh(t + 31, 30));
    TEST_ASSERT_TRUE(f.capture(t + 150).left.iqFresh);
    TEST_ASSERT_FALSE(f.capture(t + 151).left.iqFresh);
    TEST_ASSERT_TRUE(f.capture(t + 200).drive.closedLoopConfirmed);
    TEST_ASSERT_FALSE(f.capture(t + 201).drive.closedLoopConfirmed);
    TEST_ASSERT_TRUE(f.capture(t + 1500).drive.busVoltageFresh);
    const auto stale = f.capture(t + 1501);
    TEST_ASSERT_FALSE(stale.drive.busVoltageFresh);
    TEST_ASSERT_TRUE(stale.drive.busVoltageReceived);
    TEST_ASSERT_EQUAL_UINT32(1501, stale.drive.busVoltageAgeMs);
    TEST_ASSERT_EQUAL_INT32(48250, stale.drive.busVoltage);
    TEST_ASSERT_TRUE(stale.left.heartbeatReceived);
    TEST_ASSERT_FALSE(stale.left.heartbeatFresh);
    TEST_ASSERT_EQUAL_UINT8(1, stale.left.axisHealth);
    TEST_ASSERT_EQUAL_UINT8(8, stale.left.axisState);
    TEST_ASSERT_TRUE(stale.left.iqReceived);
    TEST_ASSERT_EQUAL_INT32(1125, stale.left.iqSetpoint);
    TEST_ASSERT_EQUAL_INT32(-750, stale.left.iqMeasured);
    TEST_ASSERT_FALSE(stale.right.iqReceived);
    TEST_ASSERT_EQUAL_UINT(0, f.bus.sends);
}

void test_unknown_state_and_fault_are_preserved_on_wire()
{
    Fixture f;
    f.bus.heartbeat(3, 255);
    f.bus.heartbeat(7, 8, 0x80000001u);
    f.driver.update(42);
    const auto s = f.capture(44);
    TEST_ASSERT_FALSE(s.drive.closedLoopConfirmed);
    TEST_ASSERT_EQUAL_UINT8(0, s.left.axisHealth);
    TEST_ASSERT_EQUAL_UINT8(2, s.right.axisHealth);
    TEST_ASSERT_EQUAL_UINT32(0x80000001u, s.right.axisError);
    char buffer[256]{};
    record_schema::serializeRecord(kMotorAxisStatusSchema, s.left, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("A,1,44,0,3,0,1,2,1,255,0,0,0,0,0,0,0,0,0,0,0,0,0,0,0\n", buffer);
}

void test_fresh_samples_can_be_numerically_invalid()
{
    Fixture f;
    f.bus.floats(3, OdescCanProtocol::kGetIq, NAN, INFINITY);
    f.bus.floats(7, OdescCanProtocol::kGetIq, -INFINITY, -3000000.0f);
    f.bus.floats(3, OdescCanProtocol::kGetBusVoltage, std::numeric_limits<float>::max());
    f.driver.update(0);
    const auto s = f.capture(0);
    TEST_ASSERT_TRUE(s.left.iqFresh && s.right.iqFresh && s.drive.busVoltageFresh);
    TEST_ASSERT_EQUAL_INT32(INT32_MIN, s.left.iqSetpoint);
    TEST_ASSERT_EQUAL_INT32(INT32_MIN, s.left.iqMeasured);
    TEST_ASSERT_EQUAL_INT32(INT32_MIN, s.right.iqSetpoint);
    TEST_ASSERT_EQUAL_INT32(INT32_MIN, s.right.iqMeasured);
    TEST_ASSERT_EQUAL_INT32(INT32_MIN, s.drive.busVoltage);
    TEST_ASSERT_EQUAL_INT32(INT32_MIN, motor_status::milliUnits(3000000.0f));
    TEST_ASSERT_EQUAL_INT32(1235, motor_status::milliUnits(1.2346f));
    TEST_ASSERT_EQUAL_INT32(-1235, motor_status::milliUnits(-1.2346f));
}

template<typename Schema, typename Record>
void checkBounds(const Schema& schema, const Record& record, std::size_t expected)
{
    char buffer[256]{};
    const auto length = record_schema::serializeRecord(schema, record, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_UINT(expected, length);
    TEST_ASSERT_EQUAL_UINT(length, record_schema::serializeRecord(schema, record, buffer, length + 1));
    TEST_ASSERT_EQUAL_UINT(0, record_schema::serializeRecord(schema, record, buffer, length));
    TEST_ASSERT_EQUAL_STRING("", buffer);
}

void test_maximum_wire_width_including_lf_and_space_for_nul()
{
    constexpr auto u = UINT32_MAX;
    constexpr auto i = INT32_MIN;
    constexpr auto b = UINT8_MAX;
    const MotorDriveStatus drive{u, true, u, true, true, true, true, i, true, u, true, i};
    const MotorAxisStatus axis{u, b, b, b, true, u, true, b, u, b, b, u, i, b, u,
        true, u, true, true, u, true, i, i};
    checkBounds(kMotorDriveStatusSchema, drive, 75);
    checkBounds(kMotorAxisStatusSchema, axis, 157);
}
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_unavailable_before_first_cycle_and_no_bus_access);
    RUN_TEST(test_distinct_drive_intent_attempts_and_observed_axes);
    RUN_TEST(test_bench_snapshot_with_persistent_right_idle_enqueue_failure);
    RUN_TEST(test_freshness_limits_and_stale_values_across_rollover);
    RUN_TEST(test_unknown_state_and_fault_are_preserved_on_wire);
    RUN_TEST(test_fresh_samples_can_be_numerically_invalid);
    RUN_TEST(test_maximum_wire_width_including_lf_and_space_for_nul);
    return UNITY_END();
}
