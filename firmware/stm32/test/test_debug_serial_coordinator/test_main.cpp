#include <unity.h>
#include <deque>
#include <string>
#include "observability/DebugSerialCoordinator.h"

void setUp() {}
void tearDown() {}

struct FakeSerial
{
    std::deque<uint8_t> rx;
    std::string tx;
    std::size_t space = 128;
    int available() const { return static_cast<int>(rx.size()); }
    int read()
    {
        if (rx.empty()) return -1;
        const auto byte = rx.front();
        rx.pop_front();
        return byte;
    }
    std::size_t availableForWrite() const { return space; }
    std::size_t write(const uint8_t* data, std::size_t length)
    {
        tx.append(reinterpret_cast<const char*>(data), length);
        return length;
    }
    void inject(const std::string& text)
    {
        for (char c : text) rx.push_back(static_cast<uint8_t>(c));
    }
};

struct Fixture
{
    FakeSerial serial;
    DebugSerialCoordinator coordinator;
    DebugTransaction transaction;
    NonBlockingWriter writer;
    NonBlockingWriter liveWriter;
    char buffer[96]{};
    unsigned dispatches = 0;
    unsigned liveStartsAllowed = 0;
    uint32_t now = 0;
    void tick()
    {
        coordinator.update(serial, now, transaction, liveWriter.busy(),
            [&](const ParsedDebugCommand& parsed)
            {
                ++dispatches;
                TEST_ASSERT_TRUE(transaction.start(parsed.commandId));
                transaction.finish(parsed.status == DebugParseStatus::OK
                    ? DebugError::NONE : parsed.status == DebugParseStatus::INVALID_ARGUMENTS
                        ? DebugError::INVALID_ARGUMENTS : DebugError::INVALID_COMMAND, 0);
            },
            [&]() { transaction.update(serial, writer, buffer, sizeof(buffer)); },
            [&](bool allow)
            {
                if (allow) ++liveStartsAllowed;
                liveWriter.update(serial);
            });
    }
    void drain()
    {
        for (unsigned i = 0; i < 100 && (transaction.active() || serial.available()); ++i)
            tick();
        TEST_ASSERT_FALSE(transaction.active());
        TEST_ASSERT_EQUAL_INT(0, serial.available());
    }
};

void test_partial_input_allows_live()
{
    Fixture f;
    f.serial.inject("GET_");
    f.tick();
    TEST_ASSERT_EQUAL_UINT(1, f.liveStartsAllowed);
    TEST_ASSERT_EQUAL_UINT(0, f.dispatches);
    f.now = 4000;
    f.serial.inject("PARAMS\n");
    f.tick();
    f.drain();
    TEST_ASSERT_EQUAL_STRING("OK GET_PARAMS 0\n", f.serial.tx.c_str());
}

void test_pending_command_waits_for_live_record()
{
    Fixture f;
    const char live[] = "EVENT example\n";
    TEST_ASSERT_TRUE(f.liveWriter.begin(live, sizeof(live)-1));
    f.serial.space = 2;
    f.serial.inject("GET_PARAMS\n");
    f.tick();
    TEST_ASSERT_EQUAL_UINT(0, f.dispatches);
    f.serial.inject("CLEAR_FLIGHT\n");
    f.serial.space = 128;
    f.tick();
    TEST_ASSERT_EQUAL_UINT(0, f.dispatches);
    f.tick();
    f.drain();
    TEST_ASSERT_EQUAL_UINT(1, f.dispatches);
    TEST_ASSERT_EQUAL_UINT(1, f.coordinator.stats().transactionViolationCount);
    TEST_ASSERT_EQUAL_STRING("EVENT example\nOK GET_PARAMS 0\n", f.serial.tx.c_str());
}

void test_pipelined_commands_rejected()
{
    Fixture f;
    f.serial.inject("GET_PARAMS\nCLEAR_FLIGHT\n");
    f.tick();
    f.drain();
    TEST_ASSERT_EQUAL_UINT(1, f.dispatches);
    TEST_ASSERT_EQUAL_UINT(1, f.coordinator.stats().transactionViolationCount);
    f.serial.inject("CLEAR_FLIGHT\n");
    f.tick();
    f.drain();
    TEST_ASSERT_EQUAL_UINT(2, f.dispatches);
    TEST_ASSERT_EQUAL_STRING("OK GET_PARAMS 0\nOK CLEAR_FLIGHT 0\n", f.serial.tx.c_str());
}

void test_rx_budget_with_blocked_tx()
{
    Fixture f;
    f.serial.inject("GET_PARAMS\n");
    f.serial.space = 0;
    f.tick();
    f.serial.inject(std::string(100, 'x'));
    f.tick();
    TEST_ASSERT_EQUAL_INT(68, f.serial.available());
    TEST_ASSERT_EQUAL_UINT(32, f.coordinator.stats().discardedBytes);
    TEST_ASSERT_TRUE(f.transaction.active());
    TEST_ASSERT_TRUE(f.serial.tx.empty());
    TEST_ASSERT_EQUAL_UINT(0, f.liveStartsAllowed);
}

void test_tx_progress_and_backlog_quarantine()
{
    Fixture f;
    f.serial.inject("GET_PARAMS\n");
    f.tick();
    f.serial.space = 1;
    for (unsigned i = 0; i < 16; ++i)
    {
        f.serial.inject(std::string(16, '\n') + std::string(16, '\n'));
        if (i == 0) f.serial.inject(std::string(64, '\n'));
        f.tick();
        TEST_ASSERT_EQUAL_INT(64, f.serial.available());
    }
    TEST_ASSERT_FALSE(f.transaction.active());
    TEST_ASSERT_EQUAL_STRING("OK GET_PARAMS 0\n", f.serial.tx.c_str());
    f.serial.inject("CLEAR_FLIGHT\n");
    f.serial.space = 128;
    f.drain();
    TEST_ASSERT_EQUAL_UINT(2, f.dispatches);
    TEST_ASSERT_EQUAL_STRING("OK GET_PARAMS 0\nOK CLEAR_FLIGHT 0\n", f.serial.tx.c_str());
}

void test_discarded_prefix_cannot_become_command()
{
    Fixture f;
    f.serial.inject("GET_PARAMS\n");
    f.tick();
    f.serial.inject(std::string(33, 'x'));
    f.tick();
    TEST_ASSERT_FALSE(f.transaction.active());
    f.serial.inject("CLEAR_FLIGHT\nGET_PARAMS\n");
    f.tick();
    f.drain();
    TEST_ASSERT_EQUAL_UINT(2, f.dispatches);
    TEST_ASSERT_EQUAL_STRING("OK GET_PARAMS 0\nOK GET_PARAMS 0\n", f.serial.tx.c_str());
}

void test_timeout_allows_live_and_discards_tail()
{
    Fixture f;
    f.serial.inject("GET_");
    f.tick();
    f.now = 5000;
    f.tick();
    TEST_ASSERT_EQUAL_UINT(2, f.liveStartsAllowed);
    TEST_ASSERT_EQUAL_UINT(1, f.coordinator.stats().interByteTimeoutCount);
    f.serial.inject("PARAMS\nGET_PARAMS\n");
    f.tick();
    f.drain();
    TEST_ASSERT_EQUAL_UINT(1, f.dispatches);
    TEST_ASSERT_EQUAL_STRING("OK GET_PARAMS 0\n", f.serial.tx.c_str());
}


void test_echoed_error_waits_for_live_and_partial_tx()
{
    Fixture f;
    const char live[] = "EVENT example\n";
    TEST_ASSERT_TRUE(f.liveWriter.begin(live, sizeof(live)-1));
    f.serial.space = 2;
    f.serial.inject("HELLO_42\n");
    f.tick();
    TEST_ASSERT_EQUAL_UINT(0, f.dispatches);
    f.serial.inject("GET_PARAMS\n");
    f.serial.space = 128;
    f.tick();
    f.tick();
    f.serial.space = 1;
    f.drain();
    TEST_ASSERT_EQUAL_UINT(1, f.dispatches);
    TEST_ASSERT_EQUAL_STRING("EVENT example\nERROR HELLO_42 INVALID_COMMAND 0\n", f.serial.tx.c_str());
    f.serial.space = 128;
    f.serial.inject("GET_PARAMS extra\n");
    f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT example\nERROR HELLO_42 INVALID_COMMAND 0\nERROR GET_PARAMS INVALID_ARGUMENTS 0\n", f.serial.tx.c_str());
    f.serial.inject("GET_PARAMS\n");
    f.drain();
    TEST_ASSERT_EQUAL_STRING("EVENT example\nERROR HELLO_42 INVALID_COMMAND 0\nERROR GET_PARAMS INVALID_ARGUMENTS 0\nOK GET_PARAMS 0\n", f.serial.tx.c_str());
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_partial_input_allows_live);
    RUN_TEST(test_pending_command_waits_for_live_record);
    RUN_TEST(test_pipelined_commands_rejected);
    RUN_TEST(test_rx_budget_with_blocked_tx);
    RUN_TEST(test_tx_progress_and_backlog_quarantine);
    RUN_TEST(test_discarded_prefix_cannot_become_command);
    RUN_TEST(test_timeout_allows_live_and_discards_tail);
    RUN_TEST(test_echoed_error_waits_for_live_and_partial_tx);
    return UNITY_END();
}
