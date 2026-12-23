#include <unity.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <deque>
#include <limits>
#include <string>

#include "observability/ParameterDiscoveryPublisher.h"
#include "observability/DebugSerialCoordinator.h"
#include "observability/ObservabilityDump.h"

void setUp() {}
void tearDown() {}

namespace
{
// Independent schema fixture in current control parameter registry order.
const char* const records[] = {
    "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0,NONE,-,NONE,-\n",
    "PARAM_DESC,1,kdBalance,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-\n",
    "PARAM_DESC,1,kpSpeed,FLOAT32,Nm/(m/s),0,NONE,-,NONE,-\n",
    "PARAM_DESC,1,kiSpeed,FLOAT32,Nm/m,0,NONE,-,NONE,-\n",
    "PARAM_DESC,1,maxSpeedIntegralTorque,FLOAT32,Nm,0,INCLUSIVE,0,NONE,-\n",
    "PARAM_DESC,1,kpYaw,FLOAT32,Nm/rad,0,NONE,-,NONE,-\n",
    "PARAM_DESC,1,kdYaw,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-\n",
    "PARAM_DESC,1,wheelRadius,FLOAT32,m,0.0825499967,EXCLUSIVE,0,NONE,-\n",
    "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-\n"
};

std::string expectedRecords()
{
    std::string result;
    for (const char* record : records)
        result += record;
    return result;
}

struct FakeSerial
{
    std::deque<uint8_t> rx;
    std::string tx;
    std::size_t space = 128;
    std::size_t writeLimit = 3;
    unsigned writes = 0;

    int available() const { return static_cast<int>(rx.size()); }
    int read()
    {
        if (rx.empty()) return -1;
        const auto byte = rx.front();
        rx.pop_front();
        return byte;
    }
    void inject(const char* text)
    {
        for (; *text; ++text)
            rx.push_back(static_cast<uint8_t>(*text));
    }
    std::size_t availableForWrite() const { return space; }
    std::size_t write(const uint8_t* data, std::size_t length)
    {
        TEST_ASSERT_TRUE(length <= space);
        ++writes;
        const auto count = std::min(length, writeLimit);
        tx.append(reinterpret_cast<const char*>(data), count);
        return count;
    }
};
}

void test_serializer_wire_format_and_bounds()
{
    char buffer[256]{};
    TEST_ASSERT_EQUAL_UINT(sizeof(records) / sizeof(records[0]), kControlParameterCount);
    for (std::size_t i = 0; i < kControlParameterCount; ++i)
    {
        const auto& descriptor = controlParameterRegistry()[i];
        const auto length = std::strlen(records[i]);
        TEST_ASSERT_EQUAL_UINT(length,
            serializeControlParameterDescriptor(descriptor, buffer, length + 1));
        TEST_ASSERT_EQUAL_STRING(records[i], buffer);
        TEST_ASSERT_EQUAL_UINT(0,
            serializeControlParameterDescriptor(descriptor, buffer, length));
        TEST_ASSERT_EQUAL_UINT(0,
            serializeControlParameterDescriptor(descriptor, nullptr, sizeof(buffer)));
        TEST_ASSERT_EQUAL_UINT(0,
            serializeControlParameterDescriptor(descriptor, buffer, 0));
    }
}

void test_serializer_invalid_metadata()
{
    char buffer[256]{};
    auto descriptor = controlParameterRegistry()[0];
    descriptor.minimum.kind = static_cast<ControlParameterBoundKind>(99);
    TEST_ASSERT_EQUAL_UINT(0, serializeControlParameterDescriptor(descriptor, buffer, sizeof(buffer)));
    descriptor = controlParameterRegistry()[0];
    descriptor.maximum.kind = static_cast<ControlParameterBoundKind>(99);
    TEST_ASSERT_EQUAL_UINT(0, serializeControlParameterDescriptor(descriptor, buffer, sizeof(buffer)));
    descriptor = controlParameterRegistry()[0];
    descriptor.bootDefault = std::numeric_limits<float>::quiet_NaN();
    TEST_ASSERT_EQUAL_UINT(0, serializeControlParameterDescriptor(descriptor, buffer, sizeof(buffer)));
    descriptor = controlParameterRegistry()[0];
    descriptor.minimum = {ControlParameterBoundKind::INCLUSIVE,
        std::numeric_limits<float>::infinity()};
    TEST_ASSERT_EQUAL_UINT(0, serializeControlParameterDescriptor(descriptor, buffer, sizeof(buffer)));
    descriptor = controlParameterRegistry()[0];
    descriptor.name = nullptr;
    TEST_ASSERT_EQUAL_UINT(0, serializeControlParameterDescriptor(descriptor, buffer, sizeof(buffer)));
    descriptor = controlParameterRegistry()[0];
    descriptor.unit = nullptr;
    TEST_ASSERT_EQUAL_UINT(0, serializeControlParameterDescriptor(descriptor, buffer, sizeof(buffer)));
}

void test_serializer_explicit_upper_and_lower_bounds()
{
    char buffer[256]{};
    auto descriptor = controlParameterRegistry()[0];
    descriptor.bootDefault = 0.125f;
    descriptor.minimum = {ControlParameterBoundKind::EXCLUSIVE, -0.5f};
    descriptor.maximum = {ControlParameterBoundKind::INCLUSIVE, 2.5f};
    const char expected[] = "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0.125,EXCLUSIVE,-0.5,INCLUSIVE,2.5\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(expected) - 1,
        serializeControlParameterDescriptor(descriptor, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(expected, buffer);
    descriptor.minimum = {ControlParameterBoundKind::NONE, 123.0f};
    descriptor.maximum = {ControlParameterBoundKind::EXCLUSIVE, 4.0f};
    const char unboundedMinimum[] = "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0.125,NONE,-,EXCLUSIVE,4\n";
    TEST_ASSERT_EQUAL_UINT(sizeof(unboundedMinimum) - 1,
        serializeControlParameterDescriptor(descriptor, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING(unboundedMinimum, buffer);
}

void test_publisher_backpressure_and_partial_writes()
{
    ParameterDiscoveryPublisher publisher;
    NonBlockingWriter writer;
    FakeSerial serial;
    char buffer[256]{};
    TEST_ASSERT_FALSE(publisher.active());
    publisher.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(serial.tx.empty());

    TEST_ASSERT_TRUE(publisher.start(writer));
    TEST_ASSERT_FALSE(publisher.start(writer));
    serial.space = 0;
    for (unsigned i = 0; i < 10; ++i)
        publisher.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(publisher.active());
    TEST_ASSERT_TRUE(writer.busy());
    TEST_ASSERT_EQUAL_UINT(0, publisher.publishedRecordCount());
    TEST_ASSERT_EQUAL_UINT(0, serial.writes);

    serial.space = 8;
    serial.writeLimit = 0;
    publisher.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(writer.busy());
    TEST_ASSERT_EQUAL_UINT(0, publisher.publishedRecordCount());

    serial.writeLimit = 3;
    for (unsigned i = 0; i < 1000 && publisher.active(); ++i)
    {
        const auto writes = serial.writes;
        publisher.update(serial, writer, buffer, sizeof(buffer));
        TEST_ASSERT_TRUE(serial.writes - writes <= 1);
    }
    TEST_ASSERT_FALSE(publisher.active());
    TEST_ASSERT_FALSE(writer.busy());
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::COMPLETED);
    TEST_ASSERT_EQUAL_UINT(kControlParameterCount, publisher.publishedRecordCount());
    TEST_ASSERT_EQUAL_STRING(expectedRecords().c_str(), serial.tx.c_str());
    publisher.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING(expectedRecords().c_str(), serial.tx.c_str());
}

void test_publisher_busy_writer_reset_and_restart()
{
    ParameterDiscoveryPublisher publisher;
    NonBlockingWriter writer;
    FakeSerial serial;
    char buffer[256]{};
    TEST_ASSERT_TRUE(writer.begin("other", 5));
    TEST_ASSERT_FALSE(publisher.start(writer));
    publisher.reset(writer);
    TEST_ASSERT_TRUE(writer.busy());
    writer.reset();

    TEST_ASSERT_TRUE(publisher.start(writer));
    publisher.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(writer.busy());
    // Reset before transmitting a record (defensive startup rollback).
    publisher.reset(writer);
    TEST_ASSERT_FALSE(writer.busy());
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::IDLE);
    TEST_ASSERT_TRUE(publisher.start(writer));
    for (unsigned i = 0; i < 1000 && publisher.active(); ++i)
        publisher.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::COMPLETED);
    TEST_ASSERT_TRUE(publisher.start(writer));
    TEST_ASSERT_EQUAL_UINT(0, publisher.publishedRecordCount());
}

void test_partial_failure_reports_completed_records()
{
    ParameterDiscoveryPublisher publisher;
    DebugTransaction transaction;
    NonBlockingWriter writer;
    FakeSerial serial;
    char buffer[256]{};
    TEST_ASSERT_TRUE(transaction.start(DebugCommand::GET_PARAM_DESCRIPTORS));
    TEST_ASSERT_TRUE(publisher.start(writer));
    for (unsigned i = 0; i < 100 && publisher.publishedRecordCount() == 0; ++i)
        publisher.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_UINT(1, publisher.publishedRecordCount());
    publisher.update(serial, writer, buffer, 1);
    TEST_ASSERT_TRUE(publisher.result() == PublishResult::FAILED);
    TEST_ASSERT_FALSE(writer.busy());
    TEST_ASSERT_EQUAL_UINT(1, publisher.publishedRecordCount());

    transaction.finishDump(publisher.result(), publisher.publishedRecordCount());
    for (unsigned i = 0; i < 100 && transaction.active(); ++i)
        transaction.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_FALSE(transaction.active());
    const std::string expected = std::string(records[0]) +
        "ERROR GET_PARAM_DESCRIPTORS INTERNAL_ERROR 1\n";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), serial.tx.c_str());
}

void test_coordinator_discovery_transaction()
{
    FakeSerial serial;
    DebugSerialCoordinator coordinator;
    DebugTransaction transaction;
    NonBlockingWriter writer;
    NonBlockingWriter liveWriter;
    ObservabilityDump dump;
    ParameterDiscoveryPublisher publisher;
    char buffer[256]{};
    unsigned dispatches = 0;
    unsigned liveStartsAllowed = 0;
    auto tick = [&]()
    {
        coordinator.update(serial, 0, transaction, liveWriter.busy(),
            [&](const ParsedDebugCommand& parsed)
            {
                ++dispatches;
                TEST_ASSERT_TRUE(transaction.start(parsed.commandId));
                if (parsed.status != DebugParseStatus::OK)
                {
                    transaction.finish(DebugError::INVALID_ARGUMENTS, 0);
                    return;
                }
                TEST_ASSERT_TRUE(parsed.type == DebugCommand::GET_PARAM_DESCRIPTORS);
                TEST_ASSERT_EQUAL_HEX16(0, parsed.paramsMask);
                TEST_ASSERT_TRUE(publisher.start(writer));
                TEST_ASSERT_TRUE(dump.start(ObservabilityDumpState::PARAM_DESCRIPTORS));
            },
            [&]()
            {
                if (dump.active())
                {
                    publisher.update(serial, writer, buffer, sizeof(buffer));
                    if (!publisher.active())
                    {
                        dump.stop();
                        transaction.finishDump(publisher.result(), publisher.publishedRecordCount());
                    }
                }
                if (!dump.active())
                    transaction.update(serial, writer, buffer, sizeof(buffer));
            },
            [&](bool allow)
            {
                if (allow) ++liveStartsAllowed;
                liveWriter.update(serial);
            });
    };
    const char live[] = "EVENT example\n";
    TEST_ASSERT_TRUE(liveWriter.begin(live, sizeof(live) - 1));
    serial.inject("GET_PARAM_DESCRIPTORS\n");
    tick();
    TEST_ASSERT_EQUAL_UINT(0, dispatches);
    for (unsigned i = 0; i < 100 && !transaction.active(); ++i)
        tick();
    TEST_ASSERT_TRUE(transaction.active());
    serial.space = 0;
    serial.inject("GET_PARAM_DESCRIPTORS\n"); // Rejected while first transaction is active.
    for (unsigned i = 0; i < 10; ++i) tick();
    TEST_ASSERT_EQUAL_UINT(1, dispatches);
    TEST_ASSERT_EQUAL_UINT(0, liveStartsAllowed);
    serial.space = 128;
    for (unsigned i = 0; i < 1000 && transaction.active(); ++i) tick();
    TEST_ASSERT_FALSE(transaction.active());
    TEST_ASSERT_EQUAL_UINT(0, liveStartsAllowed);
    TEST_ASSERT_EQUAL_UINT(1, dispatches);
    const std::string expected = std::string(live) + expectedRecords() + "OK GET_PARAM_DESCRIPTORS 9\n";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), serial.tx.c_str());

    tick();
    TEST_ASSERT_EQUAL_UINT(1, liveStartsAllowed);
    serial.inject("GET_PARAM_DESCRIPTORS extra\n");
    tick();
    for (unsigned i = 0; i < 100 && transaction.active(); ++i) tick();
    TEST_ASSERT_FALSE(transaction.active());
    TEST_ASSERT_EQUAL_UINT(2, dispatches);
    TEST_ASSERT_EQUAL_STRING((expected + "ERROR GET_PARAM_DESCRIPTORS INVALID_ARGUMENTS 0\n").c_str(),
        serial.tx.c_str());
}
int main(int argc, char** argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_serializer_wire_format_and_bounds);
    RUN_TEST(test_serializer_invalid_metadata);
    RUN_TEST(test_serializer_explicit_upper_and_lower_bounds);
    RUN_TEST(test_publisher_backpressure_and_partial_writes);
    RUN_TEST(test_publisher_busy_writer_reset_and_restart);
    RUN_TEST(test_partial_failure_reports_completed_records);
    RUN_TEST(test_coordinator_discovery_transaction);
    return UNITY_END();
}
