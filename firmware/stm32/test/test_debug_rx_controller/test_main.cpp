#include <unity.h>
#include <cstdint>
#include "observability/DebugRxController.h"

void setUp() {}
void tearDown() {}

using State = DebugRxController::State;
using Status = DebugParseStatus;

static ParsedDebugCommand feed(DebugRxController& rx, const char* text,
    uint32_t now = 0, bool accept = true)
{
    ParsedDebugCommand result{};
    while (*text)
        result = rx.push(static_cast<uint8_t>(*text++), now, accept);
    return result;
}

static void expectStatus(Status expected, ParsedDebugCommand result)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(expected), static_cast<int>(result.status));
}

static void expectState(State expected, const DebugRxController& rx)
{
    TEST_ASSERT_EQUAL_INT(static_cast<int>(expected), static_cast<int>(rx.state()));
}

static void expectRecovery(DebugRxController& rx, uint32_t now = 0)
{
    expectState(State::IDLE, rx);
    const auto result = feed(rx, "GET_PARAMS\n", now);
    expectStatus(Status::OK, result);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::GET_PARAMS), static_cast<int>(result.type));
}

void test_valid_lines_and_manual_input()
{
    DebugRxController rx;
    expectState(State::IDLE, rx);
    expectStatus(Status::INCOMPLETE, feed(rx, "EVENTS", 100));
    expectState(State::RECEIVING, rx);
    expectStatus(Status::INCOMPLETE, feed(rx, "_ON\r", 4000));
    const auto result = rx.push('\n', 8000, true);
    expectStatus(Status::OK, result);
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::EVENTS_ON), static_cast<int>(result.type));
    TEST_ASSERT_EQUAL_UINT32(11, rx.stats().receivedBytes);
    TEST_ASSERT_EQUAL_UINT32(0, rx.stats().discardedBytes);
    expectRecovery(rx, 8000);
}

void test_invalid_bytes_and_suffix_discard()
{
    const uint8_t invalid[] = {0, 9, 8, 31, 127, 128, 255};
    for (uint8_t byte : invalid)
    {
        DebugRxController rx;
        feed(rx, "GET_PARAMS");
        expectStatus(Status::INCOMPLETE, rx.push(byte, 0, true));
        expectState(State::DISCARDING, rx);
        const auto rejected = feed(rx, "GET_PARAMS\n");
        expectStatus(Status::INVALID_COMMAND, rejected);
        TEST_ASSERT_EQUAL_STRING("UNKNOWN", rejected.commandId.name());
        TEST_ASSERT_EQUAL_UINT32(1, rx.stats().invalidCharacterCount);
        TEST_ASSERT_EQUAL_UINT32(12, rx.stats().discardedBytes);
        expectRecovery(rx);
    }
}

void test_embedded_and_repeated_cr()
{
    const char* lines[] = {"GET_\rPARAMS\n", "GET_PARAMS\r\r\n"};
    for (const char* line : lines)
    {
        DebugRxController rx;
        expectStatus(Status::INVALID_COMMAND, feed(rx, line));
        TEST_ASSERT_EQUAL_UINT32(1, rx.stats().invalidCharacterCount);
        expectRecovery(rx);
    }
}

void test_overflow_boundary()
{
    DebugRxController rx;
    for (int i = 0; i < 255; ++i)
        expectStatus(Status::INCOMPLETE, rx.push('X', 0, true));
    expectState(State::RECEIVING, rx);
    expectStatus(Status::INVALID_COMMAND, rx.push('\n', 0, true));
    TEST_ASSERT_EQUAL_UINT32(0, rx.stats().lineOverflowCount);
    for (int i = 0; i < 256; ++i)
        rx.push('X', 0, true);
    expectState(State::DISCARDING, rx);
    expectStatus(Status::OVERFLOW, feed(rx, "GET_PARAMS\n"));
    TEST_ASSERT_EQUAL_UINT32(1, rx.stats().lineOverflowCount);
    TEST_ASSERT_EQUAL_UINT32(12, rx.stats().discardedBytes);
    expectRecovery(rx);
}

void test_inter_byte_timeout_boundary()
{
    DebugRxController rx;
    feed(rx, "GET_", 100);
    rx.update(5099);
    expectState(State::RECEIVING, rx);
    rx.update(5100);
    expectState(State::DISCARDING, rx);
    rx.update(100000);
    TEST_ASSERT_EQUAL_UINT32(1, rx.stats().interByteTimeoutCount);
    expectStatus(Status::INCOMPLETE, feed(rx, "GET_PARAMS\n", 100000));
    expectRecovery(rx, 100000);
}

void test_timeout_on_push_and_wraparound()
{
    DebugRxController rx;
    feed(rx, "GET_PARAMS", UINT32_MAX - 100u);
    expectStatus(Status::INCOMPLETE, rx.push('\n', 4899, true));
    TEST_ASSERT_EQUAL_UINT32(1, rx.stats().interByteTimeoutCount);
    expectRecovery(rx, 4899);
}

void test_total_timeout_and_precedence()
{
    DebugRxController rx;
    for (uint32_t t = 0; t <= 55000; t += 2500)
        rx.push('X', t, true);
    rx.update(59999);
    expectState(State::RECEIVING, rx);
    rx.update(60000);
    expectState(State::DISCARDING, rx);
    TEST_ASSERT_EQUAL_UINT32(1, rx.stats().commandTimeoutCount);
    TEST_ASSERT_EQUAL_UINT32(0, rx.stats().interByteTimeoutCount);
    expectStatus(Status::INCOMPLETE, rx.push('\n', 60000, true));
    expectRecovery(rx, 60000);
}

void test_transaction_violations_and_partial_tail()
{
    DebugRxController rx;
    expectStatus(Status::INCOMPLETE, feed(rx, "GET_PARAMS\n", 0, false));
    expectStatus(Status::INCOMPLETE, feed(rx, "CLEAR", 0, false));
    expectState(State::DISCARDING, rx);
    expectStatus(Status::INCOMPLETE, feed(rx, "GET_PARAMS\n", 0, true));
    TEST_ASSERT_EQUAL_UINT32(2, rx.stats().transactionViolationCount);
    TEST_ASSERT_EQUAL_UINT32(27, rx.stats().discardedBytes);
    expectRecovery(rx);
}

void test_transaction_suppresses_pending_error()
{
    DebugRxController rx;
    rx.push(0, 0, true);
    expectStatus(Status::INCOMPLETE, rx.push('\n', 0, false));
    TEST_ASSERT_EQUAL_UINT32(1, rx.stats().invalidCharacterCount);
    TEST_ASSERT_EQUAL_UINT32(1, rx.stats().transactionViolationCount);
    expectRecovery(rx);
}

void test_partial_line_invalidated_by_transaction()
{
    DebugRxController rx;
    feed(rx, "GET_");
    rx.push('P', 0, false);
    expectStatus(Status::INCOMPLETE, feed(rx, "ARAMS\n"));
    TEST_ASSERT_EQUAL_UINT32(1, rx.stats().transactionViolationCount);
    expectRecovery(rx);
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_valid_lines_and_manual_input);
    RUN_TEST(test_invalid_bytes_and_suffix_discard);
    RUN_TEST(test_embedded_and_repeated_cr);
    RUN_TEST(test_overflow_boundary);
    RUN_TEST(test_inter_byte_timeout_boundary);
    RUN_TEST(test_timeout_on_push_and_wraparound);
    RUN_TEST(test_total_timeout_and_precedence);
    RUN_TEST(test_transaction_violations_and_partial_tail);
    RUN_TEST(test_transaction_suppresses_pending_error);
    RUN_TEST(test_partial_line_invalidated_by_transaction);
    return UNITY_END();
}
