#include <unity.h>
#include <cstdint>
#include <cstring>
#include <string>
#include "observability/DebugTransaction.h"

void setUp() {}
void tearDown() {}

struct FakeTransport
{
    std::size_t space = 0;
    std::string output;
    std::size_t availableForWrite() const { return space; }
    std::size_t write(const uint8_t* data, std::size_t length)
    {
        output.append(reinterpret_cast<const char*>(data), length);
        return length;
    }
};
using State = DebugTransaction::State;
struct Fixture
{
    DebugTransaction transaction;
    NonBlockingWriter writer;
    FakeTransport transport;
    char buffer[96]{};
    void update() { transaction.update(transport, writer, buffer, sizeof(buffer)); }
    void drain()
    {
        transport.space = 3;
        for (int i = 0; i < 100 && transaction.active(); ++i) update();
        TEST_ASSERT_FALSE(transaction.active());
    }
};
void test_terminal_backpressure_and_exclusion()
{
    Fixture f;
    TEST_ASSERT_FALSE(f.transaction.active());
    TEST_ASSERT_TRUE(f.transaction.start(DebugCommand::CLEAR_FLIGHT));
    TEST_ASSERT_FALSE(f.transaction.start(DebugCommand::GET_PARAMS));
    f.transaction.finish(DebugError::NONE, 0);
    f.update();
    TEST_ASSERT_EQUAL_INT(static_cast<int>(State::TERMINAL), static_cast<int>(f.transaction.state()));
    f.update();
    TEST_ASSERT_TRUE(f.transport.output.empty());
    f.transport.space = 1;
    f.update();
    TEST_ASSERT_EQUAL_STRING("O", f.transport.output.c_str());
    TEST_ASSERT_FALSE(f.transaction.start(DebugCommand::GET_PARAMS));
    f.transport.space = 96;
    f.update();
    TEST_ASSERT_FALSE(f.writer.complete());
    TEST_ASSERT_FALSE(f.writer.busy());
    TEST_ASSERT_FALSE(f.transaction.active());
    TEST_ASSERT_EQUAL_STRING("OK CLEAR_FLIGHT 0\n", f.transport.output.c_str());
    TEST_ASSERT_TRUE(f.transaction.start(DebugCommand::GET_PARAMS));
}
void test_data_precedes_terminal()
{
    Fixture f;
    TEST_ASSERT_TRUE(f.transaction.start(DebugCommand::GET_PARAMS));
    const char data[] = "PARAMS example\n";
    TEST_ASSERT_TRUE(f.writer.begin(data, sizeof(data)-1));
    f.transaction.dataStarted();
    f.drain();
    TEST_ASSERT_EQUAL_STRING("PARAMS example\nOK GET_PARAMS 1\n", f.transport.output.c_str());
}
void test_dump_results_and_restart()
{
    Fixture f;
    TEST_ASSERT_TRUE(f.transaction.start(DebugCommand::DUMP_FAST));
    f.transaction.finishDump(PublishResult::FAILED, 12);
    f.drain();
    TEST_ASSERT_EQUAL_STRING("ERROR DUMP_FAST INTERNAL_ERROR 12\n", f.transport.output.c_str());
    f.transport.output.clear();
    TEST_ASSERT_TRUE(f.transaction.start(DebugCommand::DUMP_SLOW));
    f.transaction.finishDump(PublishResult::COMPLETED, 0);
    f.drain();
    TEST_ASSERT_EQUAL_STRING("OK DUMP_SLOW 0\n", f.transport.output.c_str());
}
void test_terminal_waits_for_busy_writer()
{
    Fixture f;
    TEST_ASSERT_TRUE(f.transaction.start(DebugCommand::GET_CAN_STATS));
    TEST_ASSERT_TRUE(f.writer.begin("x", 1));
    f.transaction.finishDump(PublishResult::COMPLETED, 7);
    f.update();
    TEST_ASSERT_EQUAL_INT(static_cast<int>(State::TERMINAL_PENDING), static_cast<int>(f.transaction.state()));
    TEST_ASSERT_TRUE(f.writer.busy());
    f.transport.space = 1;
    f.writer.update(f.transport);
    f.drain();
    TEST_ASSERT_EQUAL_STRING("xOK GET_CAN_STATS 7\n", f.transport.output.c_str());
}
void test_serialization_failure_latches_transaction()
{
    Fixture f;
    TEST_ASSERT_TRUE(f.transaction.start(DebugCommand::GET_PARAMS));
    f.transaction.finish(DebugError::NONE, 0);
    f.transaction.update(f.transport, f.writer, f.buffer, 1);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(State::FAILED), static_cast<int>(f.transaction.state()));
    TEST_ASSERT_FALSE(f.transaction.start(DebugCommand::CLEAR_FLIGHT));
    f.update();
    TEST_ASSERT_TRUE(f.transport.output.empty());
}
void test_missing_data_writer_fails()
{
    Fixture f;
    TEST_ASSERT_TRUE(f.transaction.start(DebugCommand::GET_PARAMS));
    f.transaction.dataStarted();
    f.update();
    TEST_ASSERT_EQUAL_INT(static_cast<int>(State::FAILED), static_cast<int>(f.transaction.state()));
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_terminal_backpressure_and_exclusion);
    RUN_TEST(test_data_precedes_terminal);
    RUN_TEST(test_dump_results_and_restart);
    RUN_TEST(test_terminal_waits_for_busy_writer);
    RUN_TEST(test_serialization_failure_latches_transaction);
    RUN_TEST(test_missing_data_writer_fails);
    return UNITY_END();
}
