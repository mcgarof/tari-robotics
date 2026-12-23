#include <unity.h>

#include "observability/DebugCommandParser.h"

void setUp() {}
void tearDown() {}

ParsedDebugCommand pushString(
    DebugCommandParser& parser,
    const char* text)
{
    ParsedDebugCommand result{};

    while (*text != '\0')
    {
        const ParsedDebugCommand parsed =
            parser.push(*text++);

        if (parsed.status != DebugParseStatus::INCOMPLETE)
            result = parsed;
    }

    return result;
}

void test_dump_fast()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "DUMP_FAST\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::DUMP_FAST),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_dump_slow()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "DUMP_SLOW\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::DUMP_SLOW),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_crlf()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "DUMP_FAST\r\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::DUMP_FAST),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_unknown_command()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "HELLO\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::NONE),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::INVALID_COMMAND),
        static_cast<int>(result.status));
}

void test_command_is_not_returned_before_newline()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "DUMP_FAST");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::NONE),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::INCOMPLETE),
        static_cast<int>(result.status));
}

void test_parser_accepts_next_command()
{
    DebugCommandParser parser;

    pushString(parser, "BAD\n");

    const auto result =
        pushString(parser, "DUMP_SLOW\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::DUMP_SLOW),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_overflow_discards_entire_line()
{
    DebugCommandParser parser;

    pushString(
        parser,
        "THIS COMMAND IS DEFINITELY LONGER THAN THE BUFFER DUMP_FAST,"
        "THIS COMMAND IS DEFINITELY LONGER THAN THE BUFFER DUMP_FAST,"
        "THIS COMMAND IS DEFINITELY LONGER THAN THE BUFFER DUMP_FAST,"
        "THIS COMMAND IS DEFINITELY LONGER THAN THE BUFFER DUMP_FAST,"
        "THIS COMMAND IS DEFINITELY LONGER THAN THE BUFFER DUMP_FAST,"
        "THIS COMMAND IS DEFINITELY LONGER THAN THE BUFFER DUMP_FAST\n");

    const auto result =
        pushString(parser, "DUMP_FAST\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::DUMP_FAST),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_dump_events()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "DUMP_EVENTS\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::DUMP_EVENTS),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_clear_flight()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "CLEAR_FLIGHT\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::CLEAR_FLIGHT),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_rearm_flight()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "REARM_FLIGHT\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::REARM_FLIGHT),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_get_params_command()
{
    DebugCommandParser parser;

    const ParsedDebugCommand result =
        pushString(parser, "GET_PARAMS\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::GET_PARAMS),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));

    TEST_ASSERT_EQUAL_HEX16(
        0x0000,
        result.paramsMask);
}

void test_set_params_multiple_values()
{
    DebugCommandParser parser;

    const auto result = pushString(
        parser,
        "SET_PARAMS kpBalance=12.5 kdBalance=0.8\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::SET_PARAMS),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));

    TEST_ASSERT_EQUAL_FLOAT(
        12.5f,
        result.params.kpBalance);

    TEST_ASSERT_EQUAL_FLOAT(
        0.8f,
        result.params.kdBalance);

    TEST_ASSERT_EQUAL_HEX16(
        0x0003,
        result.paramsMask);
}

void test_set_params_invalid_arguments()
{
    const char* commands[] = {
        "SET_PARAMS foo=1\n",
        "SET_PARAMS kpBalance=1 kpBalance=2\n",
        "SET_PARAMS kpBalance=abc\n",
        "SET_PARAMS kpBalance=nan\n",
        "SET_PARAMS\n",
        "SET_PARAMS kpBalance=12abc\n"
    };

    for (const char* command : commands)
    {
        DebugCommandParser parser;
        const auto result = pushString(parser, command);

        TEST_ASSERT_EQUAL_INT(
            static_cast<int>(DebugCommand::SET_PARAMS),
            static_cast<int>(result.type));

        TEST_ASSERT_EQUAL_INT(
            static_cast<int>(DebugParseStatus::INVALID_ARGUMENTS),
            static_cast<int>(result.status));
    }
}

void test_set_params_out_of_range_float()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "SET_PARAMS kpBalance=1e100\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::INVALID_ARGUMENTS),
        static_cast<int>(result.status));
}

void test_snapshot_fast()
{
    DebugCommandParser parser;

    const auto result = pushString(parser, "SNAPSHOT_FAST\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::SNAPSHOT_FAST),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_snapshot_slow()
{
    DebugCommandParser parser;

    const auto result = pushString(parser, "SNAPSHOT_SLOW\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::SNAPSHOT_SLOW),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_get_can_stats_command()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "GET_CAN_STATS\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::GET_CAN_STATS),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));

    TEST_ASSERT_EQUAL_HEX16(
        0x0000,
        result.paramsMask);
}

void test_get_can_stats_crlf()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "GET_CAN_STATS\r\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::GET_CAN_STATS),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(result.status));
}

void test_get_can_stats_rejects_arguments()
{
    DebugCommandParser parser;

    const auto result =
        pushString(parser, "GET_CAN_STATS extra\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::GET_CAN_STATS),
        static_cast<int>(result.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::INVALID_ARGUMENTS),
        static_cast<int>(result.status));
}

void test_get_can_stats_incomplete()
{
    DebugCommandParser parser;

    const auto incomplete =
        pushString(parser, "GET_CAN_STATS");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::NONE),
        static_cast<int>(incomplete.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::INCOMPLETE),
        static_cast<int>(incomplete.status));

    const auto complete = parser.push('\n');

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::GET_CAN_STATS),
        static_cast<int>(complete.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(complete.status));
}

void test_get_can_stats_consecutive_commands()
{
    DebugCommandParser parser;

    const auto first =
        pushString(parser, "GET_PARAMS\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::GET_PARAMS),
        static_cast<int>(first.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(first.status));

    const auto second =
        pushString(parser, "GET_CAN_STATS\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::GET_CAN_STATS),
        static_cast<int>(second.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(second.status));

    const auto third =
        pushString(parser, "DUMP_EVENTS\n");

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugCommand::DUMP_EVENTS),
        static_cast<int>(third.type));

    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(DebugParseStatus::OK),
        static_cast<int>(third.status));
}

void test_events_on()
{
    DebugCommandParser parser;
    const auto result = pushString(parser, "EVENTS_ON\n");
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::EVENTS_ON), static_cast<int>(result.type));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OK), static_cast<int>(result.status));
    TEST_ASSERT_EQUAL_HEX16(0, result.paramsMask);
}

void test_events_off_crlf()
{
    DebugCommandParser parser;
    const auto result = pushString(parser, "EVENTS_OFF\r\n");
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::EVENTS_OFF), static_cast<int>(result.type));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OK), static_cast<int>(result.status));
    TEST_ASSERT_EQUAL_HEX16(0, result.paramsMask);
}

void test_events_invalid_commands()
{
    DebugCommandParser parser;
    const char* commands[] = {"EVENTS\n", "EVENTS ON\n", "EVENTS OFF\n", "events_on\n", "EVENTS  ON\n"};
    for (const char* command : commands)
    {
        const auto result = pushString(parser, command);
        TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::NONE), static_cast<int>(result.type));
        TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::INVALID_COMMAND), static_cast<int>(result.status));
    }
}

void test_events_incomplete_and_consecutive()
{
    DebugCommandParser parser;
    const auto incomplete = pushString(parser, "EVENTS_ON");
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::INCOMPLETE), static_cast<int>(incomplete.status));
    const auto on = parser.push('\n');
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::EVENTS_ON), static_cast<int>(on.type));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OK), static_cast<int>(on.status));
    const auto off = pushString(parser, "EVENTS_OFF\n");
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::EVENTS_OFF), static_cast<int>(off.type));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OK), static_cast<int>(off.status));
    const auto next = pushString(parser, "GET_PARAMS\n");
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::GET_PARAMS), static_cast<int>(next.type));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OK), static_cast<int>(next.status));
}


void test_terminal_identifier_echo()
{
    DebugCommandParser parser;
    const auto unknown = pushString(parser, "Hello_42 anything\n");
    const auto known = pushString(parser, "SET_PARAMS kpBalance=1\n");
    TEST_ASSERT_EQUAL_STRING("Hello_42", unknown.commandId.name());
    TEST_ASSERT_EQUAL_STRING("SET_PARAMS", known.commandId.name());
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::INVALID_COMMAND), static_cast<int>(unknown.status));
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OK), static_cast<int>(known.status));
    const auto bad = pushString(parser, "SET_PARAMS invalid\n");
    TEST_ASSERT_EQUAL_STRING("SET_PARAMS", bad.commandId.name());
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::INVALID_ARGUMENTS), static_cast<int>(bad.status));
}

void test_single_token_grammar()
{
    DebugCommandParser parser;
    const char* oldCommands[] = {"DUMP FAST\n", "DUMP SLOW\n", "DUMP EVENTS\n",
        "SNAPSHOT FAST\n", "SNAPSHOT SLOW\n", "CLEAR FLIGHT\n", "REARM FLIGHT\n",
        "EVENTS ON\n", "EVENTS OFF\n"};
    const char* names[] = {"DUMP", "DUMP", "DUMP", "SNAPSHOT", "SNAPSHOT",
        "CLEAR", "REARM", "EVENTS", "EVENTS"};
    for (std::size_t i = 0; i < sizeof(oldCommands)/sizeof(oldCommands[0]); ++i)
    {
        const auto result = pushString(parser, oldCommands[i]);
        TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::INVALID_COMMAND), static_cast<int>(result.status));
        TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugCommand::NONE), static_cast<int>(result.type));
        TEST_ASSERT_EQUAL_STRING(names[i], result.commandId.name());
    }
    const auto extra = pushString(parser, "EVENTS_ON extra\n");
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::INVALID_ARGUMENTS), static_cast<int>(extra.status));
    TEST_ASSERT_EQUAL_STRING("EVENTS_ON", extra.commandId.name());
    const auto lower = pushString(parser, "events_on\n");
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::INVALID_COMMAND), static_cast<int>(lower.status));
    TEST_ASSERT_EQUAL_STRING("events_on", lower.commandId.name());
}

void test_identifier_boundaries_and_reset()
{
    DebugCommandParser parser;
    const char* maxName = "ABCDEFGHIJKLMNOPQRSTUVWXYZ123456";
    const auto full = pushString(parser, "ABCDEFGHIJKLMNOPQRSTUVWXYZ123456\n");
    TEST_ASSERT_EQUAL_STRING(maxName, full.commandId.name());
    const char* malformed[] = {"ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567\n", "\n",
        " GET_PARAMS\n", "3DUMP\n", "GET-PARAMS\n", "_NAME\n"};
    for (const char* command : malformed)
    {
        const auto result = pushString(parser, command);
        TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::INVALID_COMMAND), static_cast<int>(result.status));
        TEST_ASSERT_EQUAL_STRING("UNKNOWN", result.commandId.name());
    }
    for (int i = 0; i < 256; ++i)
        parser.push('X');
    const auto overflow = parser.push('\n');
    TEST_ASSERT_EQUAL_INT(static_cast<int>(DebugParseStatus::OVERFLOW), static_cast<int>(overflow.status));
    TEST_ASSERT_EQUAL_STRING("UNKNOWN", overflow.commandId.name());
    const auto next = pushString(parser, "GET_PARAMS\n");
    TEST_ASSERT_EQUAL_STRING("GET_PARAMS", next.commandId.name());
    TEST_ASSERT_EQUAL_STRING(maxName, full.commandId.name());
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();

    RUN_TEST(test_dump_fast);
    RUN_TEST(test_dump_slow);
    RUN_TEST(test_crlf);
    RUN_TEST(test_unknown_command);
    RUN_TEST(test_command_is_not_returned_before_newline);
    RUN_TEST(test_parser_accepts_next_command);
    RUN_TEST(test_overflow_discards_entire_line);
    RUN_TEST(test_dump_events);
    RUN_TEST(test_clear_flight);
    RUN_TEST(test_rearm_flight);
    RUN_TEST(test_get_params_command);
    RUN_TEST(test_set_params_multiple_values);
    RUN_TEST(test_set_params_invalid_arguments);
    RUN_TEST(test_set_params_out_of_range_float);
    RUN_TEST(test_snapshot_fast);
    RUN_TEST(test_snapshot_slow);
    RUN_TEST(test_get_can_stats_command);
    RUN_TEST(test_get_can_stats_crlf);
    RUN_TEST(test_get_can_stats_rejects_arguments);
    RUN_TEST(test_get_can_stats_incomplete);
    RUN_TEST(test_get_can_stats_consecutive_commands);

    RUN_TEST(test_events_on);
    RUN_TEST(test_events_off_crlf);
    RUN_TEST(test_events_invalid_commands);
    RUN_TEST(test_events_incomplete_and_consecutive);

    RUN_TEST(test_terminal_identifier_echo);
    RUN_TEST(test_single_token_grammar);
    RUN_TEST(test_identifier_boundaries_and_reset);
    return UNITY_END();
}
