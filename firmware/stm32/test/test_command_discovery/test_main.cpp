#include <unity.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <deque>
#include <string>

#include "observability/CommandDiscoveryPublisher.h"
#include "observability/DebugSerialCoordinator.h"
#include "observability/ObservabilityDump.h"

void setUp() {}
void tearDown() {}

namespace
{
// Independent schema fixture in current firmware enum order.
const char* const records[] = {
    "CMD,1,DUMP_EVENTS,EVENTS,READ_ONLY,NONE\n",
    "CMD,1,DUMP_FAST,FLIGHT_RECORDER,READ_ONLY,NONE\n",
    "CMD,1,DUMP_SLOW,FLIGHT_RECORDER,READ_ONLY,NONE\n",
    "CMD,1,CLEAR_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE\n",
    "CMD,1,REARM_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE\n",
    "CMD,1,SNAPSHOT_FAST,FLIGHT_RECORDER,STATE_CHANGING,NONE\n",
    "CMD,1,SNAPSHOT_SLOW,FLIGHT_RECORDER,STATE_CHANGING,NONE\n",
    "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE\n",
    "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS\n",
    "CMD,1,GET_CAN_STATS,DIAGNOSTICS,READ_ONLY,NONE\n",
    "CMD,1,EVENTS_ON,EVENTS,STATE_CHANGING,NONE\n",
    "CMD,1,EVENTS_OFF,EVENTS,STATE_CHANGING,NONE\n",
    "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE\n",
    "CMD,1,GET_PARAM_DESCRIPTORS,PARAMETERS,READ_ONLY,NONE\n",
    "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE\n",
    "CMD,1,GET_RECORD_SCHEMAS,SYSTEM,READ_ONLY,NONE\n",
    "CMD,1,GET_FLIGHT_STATUS,FLIGHT_RECORDER,READ_ONLY,NONE\n",
    "CMD,1,GET_MOTION_TEST_STATUS,DIAGNOSTICS,READ_ONLY,NONE\n",
    "CMD,1,START_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NAMED_PARAMETERS\n",
    "CMD,1,ABORT_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NONE\n",
    "CMD,1,GET_ROBOT_STATUS,DIAGNOSTICS,READ_ONLY,NONE\n",
    "CMD,1,GET_MOTOR_STATUS,DIAGNOSTICS,READ_ONLY,NONE\n"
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
    TEST_ASSERT_EQUAL_UINT(sizeof(records) / sizeof(records[0]), kDebugCommandCount);
    for (std::size_t i = 0; i < kDebugCommandCount; ++i)
    {
        const auto& descriptor = debugCommandRegistry()[i];
        const auto length = std::strlen(records[i]);
        TEST_ASSERT_EQUAL_UINT(length,
            serializeCommandDescriptor(descriptor, buffer, length + 1));
        TEST_ASSERT_EQUAL_STRING(records[i], buffer);
        TEST_ASSERT_EQUAL_UINT(0,
            serializeCommandDescriptor(descriptor, buffer, length));
        TEST_ASSERT_EQUAL_UINT(0,
            serializeCommandDescriptor(descriptor, nullptr, sizeof(buffer)));
        TEST_ASSERT_EQUAL_UINT(0,
            serializeCommandDescriptor(descriptor, buffer, 0));
    }
}

void test_serializer_invalid_metadata()
{
    char buffer[256]{};
    auto descriptor = debugCommandRegistry()[0];
    descriptor.category = static_cast<DebugCommandCategory>(99);
    TEST_ASSERT_EQUAL_UINT(0, serializeCommandDescriptor(descriptor, buffer, sizeof(buffer)));
    descriptor = debugCommandRegistry()[0];
    descriptor.access = static_cast<DebugCommandAccess>(99);
    TEST_ASSERT_EQUAL_UINT(0, serializeCommandDescriptor(descriptor, buffer, sizeof(buffer)));
    descriptor = debugCommandRegistry()[0];
    descriptor.arguments = static_cast<DebugArgumentType>(99);
    TEST_ASSERT_EQUAL_UINT(0, serializeCommandDescriptor(descriptor, buffer, sizeof(buffer)));
    descriptor = debugCommandRegistry()[0];
    descriptor.name = nullptr;
    TEST_ASSERT_EQUAL_UINT(0, serializeCommandDescriptor(descriptor, buffer, sizeof(buffer)));
}

void test_publisher_backpressure_and_partial_writes()
{
    CommandDiscoveryPublisher publisher;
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
    TEST_ASSERT_EQUAL_UINT(kDebugCommandCount, publisher.publishedRecordCount());
    TEST_ASSERT_EQUAL_STRING(expectedRecords().c_str(), serial.tx.c_str());
    publisher.update(serial, writer, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING(expectedRecords().c_str(), serial.tx.c_str());
}

void test_publisher_busy_writer_reset_and_restart()
{
    CommandDiscoveryPublisher publisher;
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
    CommandDiscoveryPublisher publisher;
    DebugTransaction transaction;
    NonBlockingWriter writer;
    FakeSerial serial;
    char buffer[256]{};
    TEST_ASSERT_TRUE(transaction.start(DebugCommand::GET_COMMANDS));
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
        "ERROR GET_COMMANDS INTERNAL_ERROR 1\n";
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
    CommandDiscoveryPublisher publisher;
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
                TEST_ASSERT_TRUE(parsed.type == DebugCommand::GET_COMMANDS);
                TEST_ASSERT_TRUE(publisher.start(writer));
                TEST_ASSERT_TRUE(dump.start(ObservabilityDumpState::COMMANDS));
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
    serial.inject("GET_COMMANDS\n");
    tick();
    TEST_ASSERT_EQUAL_UINT(0, dispatches);
    for (unsigned i = 0; i < 100 && !transaction.active(); ++i)
        tick();
    TEST_ASSERT_TRUE(transaction.active());
    serial.space = 0;
    serial.inject("GET_COMMANDS\n"); // Rejected while first transaction is active.
    for (unsigned i = 0; i < 10; ++i) tick();
    TEST_ASSERT_EQUAL_UINT(1, dispatches);
    TEST_ASSERT_EQUAL_UINT(0, liveStartsAllowed);
    serial.space = 128;
    for (unsigned i = 0; i < 1000 && transaction.active(); ++i) tick();
    TEST_ASSERT_FALSE(transaction.active());
    TEST_ASSERT_EQUAL_UINT(0, liveStartsAllowed);
    TEST_ASSERT_EQUAL_UINT(1, dispatches);
    const std::string expected = std::string(live) + expectedRecords() + "OK GET_COMMANDS 22\n";
    TEST_ASSERT_EQUAL_STRING(expected.c_str(), serial.tx.c_str());

    tick();
    TEST_ASSERT_EQUAL_UINT(1, liveStartsAllowed);
    serial.inject("GET_COMMANDS extra\n");
    tick();
    for (unsigned i = 0; i < 100 && transaction.active(); ++i) tick();
    TEST_ASSERT_FALSE(transaction.active());
    TEST_ASSERT_EQUAL_UINT(2, dispatches);
    TEST_ASSERT_EQUAL_STRING((expected + "ERROR GET_COMMANDS INVALID_ARGUMENTS 0\n").c_str(),
        serial.tx.c_str());
}
int main(int argc, char** argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_serializer_wire_format_and_bounds);
    RUN_TEST(test_serializer_invalid_metadata);
    RUN_TEST(test_publisher_backpressure_and_partial_writes);
    RUN_TEST(test_publisher_busy_writer_reset_and_restart);
    RUN_TEST(test_partial_failure_reports_completed_records);
    RUN_TEST(test_coordinator_discovery_transaction);
    return UNITY_END();
}
