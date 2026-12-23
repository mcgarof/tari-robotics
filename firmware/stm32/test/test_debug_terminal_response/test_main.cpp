#include <unity.h>
#include <cstdint>
#include <cstring>
#include <string>
#include "observability/DebugTerminalResponse.h"

void setUp() {}
void tearDown() {}

void test_command_names()
{
    const DebugCommand commands[] = {DebugCommand::NONE, DebugCommand::DUMP_EVENTS,
        DebugCommand::DUMP_FAST, DebugCommand::DUMP_SLOW, DebugCommand::CLEAR_FLIGHT,
        DebugCommand::REARM_FLIGHT, DebugCommand::SNAPSHOT_FAST, DebugCommand::SNAPSHOT_SLOW,
        DebugCommand::GET_PARAMS, DebugCommand::SET_PARAMS, DebugCommand::GET_CAN_STATS,
        DebugCommand::EVENTS_ON, DebugCommand::EVENTS_OFF};
    const char* names[] = {"UNKNOWN", "DUMP_EVENTS", "DUMP_FAST", "DUMP_SLOW",
        "CLEAR_FLIGHT", "REARM_FLIGHT", "SNAPSHOT_FAST", "SNAPSHOT_SLOW",
        "GET_PARAMS", "SET_PARAMS", "GET_CAN_STATS", "EVENTS_ON", "EVENTS_OFF"};
    for (std::size_t i = 0; i < sizeof(commands)/sizeof(commands[0]); ++i)
        TEST_ASSERT_EQUAL_STRING(names[i], debugCommandName(commands[i]));
}
void test_error_names()
{
    const DebugError errors[] = {DebugError::INVALID_COMMAND, DebugError::INVALID_ARGUMENTS,
        DebugError::OVERFLOW, DebugError::INVALID_STATE, DebugError::INVALID_VALUE,
        DebugError::NOT_AVAILABLE, DebugError::INTERNAL_ERROR};
    const char* names[] = {"INVALID_COMMAND", "INVALID_ARGUMENTS", "OVERFLOW",
        "INVALID_STATE", "INVALID_VALUE", "NOT_AVAILABLE", "INTERNAL_ERROR"};
    for (std::size_t i = 0; i < sizeof(errors)/sizeof(errors[0]); ++i)
        TEST_ASSERT_EQUAL_STRING(names[i], debugErrorName(errors[i]));
}
void test_success_and_error()
{
    char buffer[96]{};
    TEST_ASSERT_EQUAL_UINT(strlen("OK GET_CAN_STATS 7\n"),
        serializeDebugTerminal(DebugCommand::GET_CAN_STATS, DebugError::NONE, 7, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("OK GET_CAN_STATS 7\n", buffer);
    TEST_ASSERT_EQUAL_UINT(strlen("ERROR DUMP_FAST INTERNAL_ERROR 2263\n"),
        serializeDebugTerminal(DebugCommand::DUMP_FAST, DebugError::INTERNAL_ERROR, 2263, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("ERROR DUMP_FAST INTERNAL_ERROR 2263\n", buffer);
    serializeDebugTerminal(DebugCommand::NONE, DebugError::OVERFLOW, 0, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("ERROR UNKNOWN OVERFLOW 0\n", buffer);
}
void test_events_terminal_responses()
{
    char buffer[96]{};
    TEST_ASSERT_EQUAL_UINT(strlen("OK EVENTS_ON 0\n"),
        serializeDebugTerminal(DebugCommand::EVENTS_ON, DebugError::NONE, 0, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("OK EVENTS_ON 0\n", buffer);
    TEST_ASSERT_EQUAL_UINT(strlen("OK EVENTS_OFF 0\n"),
        serializeDebugTerminal(DebugCommand::EVENTS_OFF, DebugError::NONE, 0, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("OK EVENTS_OFF 0\n", buffer);
    TEST_ASSERT_EQUAL_UINT(strlen("ERROR EVENTS_ON INTERNAL_ERROR 0\n"),
        serializeDebugTerminal(DebugCommand::EVENTS_ON, DebugError::INTERNAL_ERROR, 0, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("ERROR EVENTS_ON INTERNAL_ERROR 0\n", buffer);
}
void test_buffer_boundaries()
{
    char buffer[sizeof("OK GET_PARAMS 1\n")]{};
    TEST_ASSERT_EQUAL_UINT(0, serializeDebugTerminal(DebugCommand::GET_PARAMS, DebugError::NONE, 1, nullptr, sizeof(buffer)));
    TEST_ASSERT_EQUAL_UINT(0, serializeDebugTerminal(DebugCommand::GET_PARAMS, DebugError::NONE, 1, buffer, 0));
    TEST_ASSERT_EQUAL_UINT(0, serializeDebugTerminal(DebugCommand::GET_PARAMS, DebugError::NONE, 1, buffer, sizeof(buffer)-1));
    TEST_ASSERT_EQUAL_UINT(sizeof(buffer)-1, serializeDebugTerminal(DebugCommand::GET_PARAMS, DebugError::NONE, 1, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("OK GET_PARAMS 1\n", buffer);
}


void test_echoed_terminal_identifier()
{
    DebugCommandId id;
    char buffer[96]{};
    TEST_ASSERT_TRUE(id.assign("Hello_42", 8));
    TEST_ASSERT_EQUAL_UINT(strlen("ERROR Hello_42 INVALID_COMMAND 0\n"),
        serializeDebugTerminal(id, DebugError::INVALID_COMMAND, 0, buffer, sizeof(buffer)));
    TEST_ASSERT_EQUAL_STRING("ERROR Hello_42 INVALID_COMMAND 0\n", buffer);
    TEST_ASSERT_FALSE(id.assign("BAD\nOK", 6));
    serializeDebugTerminal(id, DebugError::INVALID_COMMAND, 0, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("ERROR UNKNOWN INVALID_COMMAND 0\n", buffer);
    const char* maxName = "ABCDEFGHIJKLMNOPQRSTUVWXYZ123456";
    TEST_ASSERT_TRUE(id.assign(maxName, strlen(maxName)));
    serializeDebugTerminal(id, DebugError::INVALID_ARGUMENTS, 0, buffer, sizeof(buffer));
    TEST_ASSERT_EQUAL_STRING("ERROR ABCDEFGHIJKLMNOPQRSTUVWXYZ123456 INVALID_ARGUMENTS 0\n", buffer);
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_command_names);
    RUN_TEST(test_error_names);
    RUN_TEST(test_success_and_error);
    RUN_TEST(test_buffer_boundaries);
    RUN_TEST(test_events_terminal_responses);
    RUN_TEST(test_echoed_terminal_identifier);
    return UNITY_END();
}
