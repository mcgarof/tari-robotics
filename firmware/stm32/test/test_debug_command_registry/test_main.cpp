#include <unity.h>
#include <cstring>
#include <cstdio>

#include "observability/DebugCommandRegistry.h"
#include "observability/DebugCommandParser.h"
#include "observability/DebugTerminalResponse.h"

void setUp() {}
void tearDown() {}

namespace
{
using Category = DebugCommandCategory;
using Access = DebugCommandAccess;
using Arguments = DebugArgumentType;

// Independent expected wire contract, not derived from the registry.
constexpr DebugCommandDescriptor expected[] = {
    {DebugCommand::GET_PARAMS, "GET_PARAMS", Category::PARAMETERS,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::SET_PARAMS, "SET_PARAMS", Category::PARAMETERS,
        Access::STATE_CHANGING, Arguments::NAMED_PARAMETERS},
    {DebugCommand::GET_CAN_STATS, "GET_CAN_STATS", Category::DIAGNOSTICS,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::DUMP_EVENTS, "DUMP_EVENTS", Category::EVENTS,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::DUMP_FAST, "DUMP_FAST", Category::FLIGHT_RECORDER,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::DUMP_SLOW, "DUMP_SLOW", Category::FLIGHT_RECORDER,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::SNAPSHOT_FAST, "SNAPSHOT_FAST", Category::FLIGHT_RECORDER,
        Access::STATE_CHANGING, Arguments::NONE},
    {DebugCommand::SNAPSHOT_SLOW, "SNAPSHOT_SLOW", Category::FLIGHT_RECORDER,
        Access::STATE_CHANGING, Arguments::NONE},
    {DebugCommand::CLEAR_FLIGHT, "CLEAR_FLIGHT", Category::FLIGHT_RECORDER,
        Access::DESTRUCTIVE, Arguments::NONE},
    {DebugCommand::REARM_FLIGHT, "REARM_FLIGHT", Category::FLIGHT_RECORDER,
        Access::DESTRUCTIVE, Arguments::NONE},
    {DebugCommand::EVENTS_ON, "EVENTS_ON", Category::EVENTS,
        Access::STATE_CHANGING, Arguments::NONE},
    {DebugCommand::EVENTS_OFF, "EVENTS_OFF", Category::EVENTS,
        Access::STATE_CHANGING, Arguments::NONE},
    {DebugCommand::GET_COMMANDS, "GET_COMMANDS", Category::SYSTEM,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::GET_PARAM_DESCRIPTORS, "GET_PARAM_DESCRIPTORS", Category::PARAMETERS,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::GET_FIRMWARE_INFO, "GET_FIRMWARE_INFO", Category::SYSTEM,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::GET_RECORD_SCHEMAS, "GET_RECORD_SCHEMAS", Category::SYSTEM,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::GET_FLIGHT_STATUS, "GET_FLIGHT_STATUS", Category::FLIGHT_RECORDER,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::GET_MOTION_TEST_STATUS, "GET_MOTION_TEST_STATUS", Category::DIAGNOSTICS,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::START_MOTION_TEST, "START_MOTION_TEST", Category::DIAGNOSTICS,
        Access::STATE_CHANGING, Arguments::NAMED_PARAMETERS},
    {DebugCommand::ABORT_MOTION_TEST, "ABORT_MOTION_TEST", Category::DIAGNOSTICS,
        Access::STATE_CHANGING, Arguments::NONE},
    {DebugCommand::GET_ROBOT_STATUS, "GET_ROBOT_STATUS", Category::DIAGNOSTICS,
        Access::READ_ONLY, Arguments::NONE},
    {DebugCommand::GET_MOTOR_STATUS, "GET_MOTOR_STATUS", Category::DIAGNOSTICS,
        Access::READ_ONLY, Arguments::NONE}
};

ParsedDebugCommand parse(DebugCommandParser& parser, const char* input)
{
    ParsedDebugCommand result{};
    while (*input)
        result = parser.push(*input++);
    return result;
}
}

void test_registry_completeness_and_uniqueness()
{
    TEST_ASSERT_EQUAL_UINT(sizeof(expected) / sizeof(expected[0]), kDebugCommandCount);
    const auto& descriptors = debugCommandRegistry();
    for (std::size_t i = 0; i < kDebugCommandCount; ++i)
    {
        const auto& current = descriptors[i];
        DebugCommandId id;
        TEST_ASSERT_TRUE(id.assign(current.name, std::strlen(current.name)));
        TEST_ASSERT_TRUE(std::strcmp(current.name, "UNKNOWN") != 0);

        for (std::size_t j = i + 1; j < kDebugCommandCount; ++j)
        {
            TEST_ASSERT_TRUE(current.command != descriptors[j].command);
            TEST_ASSERT_TRUE(std::strcmp(current.name, descriptors[j].name) != 0);
        }
    }
}

void test_lookup_and_metadata()
{
    for (const auto& item : expected)
    {
        const auto* descriptor = findDebugCommand(item.command);
        TEST_ASSERT_TRUE(descriptor != nullptr);
        TEST_ASSERT_TRUE(descriptor == findDebugCommand(item.name));
        TEST_ASSERT_EQUAL_STRING(item.name, descriptor->name);
        TEST_ASSERT_TRUE(item.command == descriptor->command);
        TEST_ASSERT_TRUE(item.category == descriptor->category);
        TEST_ASSERT_TRUE(item.access == descriptor->access);
        TEST_ASSERT_TRUE(item.arguments == descriptor->arguments);
    }
}

void test_invalid_and_exact_lookup()
{
    const char* invalidNames[] = {nullptr, "", "UNKNOWN", "HELLO", "get_params",
        "GET_PARAM", "GET_PARAMS_EXTRA", "GET_PARAMS ", " SET_PARAMS"};
    for (const char* name : invalidNames)
        TEST_ASSERT_TRUE(findDebugCommand(name) == nullptr);

    const DebugCommand invalidCommands[] = {DebugCommand::NONE,
        DebugCommand::COUNT, static_cast<DebugCommand>(-1),
        static_cast<DebugCommand>(1000)};
    for (const auto command : invalidCommands)
    {
        TEST_ASSERT_TRUE(findDebugCommand(command) == nullptr);
        TEST_ASSERT_EQUAL_STRING("UNKNOWN", debugCommandName(command));
    }
}

void test_registry_parser_and_terminal_consistency()
{
    DebugCommandParser parser;
    char input[256]{};
    char terminal[96]{};
    char expectedTerminal[96]{};

    for (const auto& item : expected)
    {
        const char* args = item.command == DebugCommand::START_MOTION_TEST
            ? " profile=STEP velocity=0.1 steering=0 baseline_ms=100 excitation_ms=200 recovery_ms=100"
            : item.arguments == Arguments::NAMED_PARAMETERS ? " kpBalance=12.5" : "";
        std::snprintf(input, sizeof(input), "%s%s\n", item.name, args);
        const auto parsed = parse(parser, input);
        TEST_ASSERT_TRUE(parsed.status == DebugParseStatus::OK);
        TEST_ASSERT_TRUE(parsed.type == item.command);
        TEST_ASSERT_EQUAL_STRING(item.name, parsed.commandId.name());
        TEST_ASSERT_EQUAL_STRING(item.name, debugCommandName(item.command));

        std::snprintf(expectedTerminal, sizeof(expectedTerminal), "OK %s 0\n", item.name);
        TEST_ASSERT_TRUE(serializeDebugTerminal(item.command, DebugError::NONE,
            0, terminal, sizeof(terminal)) != 0);
        TEST_ASSERT_EQUAL_STRING(expectedTerminal, terminal);

        std::snprintf(input, sizeof(input), "%s%s\n", item.name,
            item.arguments == Arguments::NAMED_PARAMETERS ? "" : " extra");
        const auto rejected = parse(parser, input);
        TEST_ASSERT_TRUE(rejected.status == DebugParseStatus::INVALID_ARGUMENTS);
        TEST_ASSERT_TRUE(rejected.type == item.command);
        TEST_ASSERT_EQUAL_STRING(item.name, rejected.commandId.name());
    }

    const auto unknown = parse(parser, "GET_PARAMS_EXTRA\n");
    TEST_ASSERT_TRUE(unknown.status == DebugParseStatus::INVALID_COMMAND);
    TEST_ASSERT_TRUE(unknown.type == DebugCommand::NONE);
    TEST_ASSERT_EQUAL_STRING("GET_PARAMS_EXTRA", unknown.commandId.name());
    TEST_ASSERT_TRUE(serializeDebugTerminal(unknown.commandId, DebugError::INVALID_COMMAND,
        0, terminal, sizeof(terminal)) != 0);
    TEST_ASSERT_EQUAL_STRING("ERROR GET_PARAMS_EXTRA INVALID_COMMAND 0\n", terminal);
}

int main(int argc, char** argv)
{
    UNITY_BEGIN();
    RUN_TEST(test_registry_completeness_and_uniqueness);
    RUN_TEST(test_lookup_and_metadata);
    RUN_TEST(test_invalid_and_exact_lookup);
    RUN_TEST(test_registry_parser_and_terminal_consistency);
    return UNITY_END();
}
