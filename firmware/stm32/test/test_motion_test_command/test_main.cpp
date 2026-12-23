#include <unity.h>
#include <string>
#include "observability/DebugCommandParser.h"

void setUp() {}
void tearDown() {}

namespace
{
ParsedDebugCommand parse(const std::string& line)
{
    DebugCommandParser parser;
    ParsedDebugCommand result{};
    for (const char c : line)
        result = parser.push(c);
    return result;
}
}

void test_complete_step_and_order_independence()
{
    const auto result = parse("START_MOTION_TEST recovery_ms=50 steering=-0.2 "
        "excitation_ms=300 baseline_ms=0 velocity=1.25e-1 profile=STEP\r\n");
    TEST_ASSERT_TRUE(result.status == DebugParseStatus::OK);
    TEST_ASSERT_TRUE(result.type == DebugCommand::START_MOTION_TEST);
    TEST_ASSERT_EQUAL_FLOAT(0.125f, result.motionStep.target.velocity);
    TEST_ASSERT_EQUAL_FLOAT(-0.2f, result.motionStep.target.steering);
    TEST_ASSERT_EQUAL_UINT32(0, result.motionStep.baselineMs);
    TEST_ASSERT_EQUAL_UINT32(300, result.motionStep.excitationMs);
    TEST_ASSERT_EQUAL_UINT32(50, result.motionStep.recoveryMs);
    TEST_ASSERT_EQUAL_UINT(0, result.paramsMask);
    TEST_ASSERT_FALSE(result.captureFlight);
}

void test_missing_duplicate_unknown_and_malformed_fields()
{
    const char* invalid[] = {
        "",
        " profile=STEP velocity=0.1 steering=0 baseline_ms=0 excitation_ms=100",
        " profile=STEP velocity=0.1 steering=0 baseline_ms=0 excitation_ms=100 recovery_ms=0 velocity=0.2",
        " profile=STEP velocity=0.1 steering=0 baseline_ms=0 excitation_ms=100 recovery_ms=0 extra=1",
        " profile=STEP velocity= steering=0 baseline_ms=0 excitation_ms=100 recovery_ms=0",
        " profile=STEP velocity= 0.1 steering=0 baseline_ms=0 excitation_ms=100 recovery_ms=0",
        " profile=STEP velocity=0.1 steering=0 baseline_ms=0 excitation_ms 100 recovery_ms=0",
        " profile=STEP velocity=0.1 steering=0 baseline_ms=0 excitation_ms=100 recovery_ms=0=1",
        " kpBalance=12",
    };
    for (const auto* args : invalid)
    {
        const auto result = parse(std::string("START_MOTION_TEST") + args + "\n");
        TEST_ASSERT_TRUE(result.status == DebugParseStatus::INVALID_ARGUMENTS);
        TEST_ASSERT_TRUE(result.type == DebugCommand::START_MOTION_TEST);
        TEST_ASSERT_EQUAL_UINT32(0, result.motionStep.excitationMs);
    }
}

void test_profile_discriminator_is_required_and_exact()
{
    const std::string fields =
        " velocity=0.1 steering=0 baseline_ms=0 excitation_ms=100 recovery_ms=0";
    const auto valid = parse("START_MOTION_TEST profile=STEP" + fields + "\n");
    TEST_ASSERT_TRUE(valid.status == DebugParseStatus::OK);

    const char* invalid[] = {
        "",
        " profile=",
        " profile=RAMP",
        " profile=SINE",
        " profile=step",
        " profile=STEP profile=STEP",
        " profile=STEP profile=RAMP",
        " profile=STEP ramp_up_ms=100",
    };
    for (const auto* profile : invalid)
    {
        const auto result = parse(std::string("START_MOTION_TEST") + profile +
            fields + "\n");
        TEST_ASSERT_TRUE(result.status == DebugParseStatus::INVALID_ARGUMENTS);
        TEST_ASSERT_EQUAL_UINT32(0, result.motionStep.excitationMs);
    }
}

void test_duration_syntax_and_uint32_overflow()
{
    const char* invalid[] = {"-1", "+1", "1.0", "1e2", "4294967296", "0x10", "123junk"};
    for (const auto* duration : invalid)
    {
        const auto result = parse(std::string("START_MOTION_TEST profile=STEP velocity=0.1 steering=0 "
            "baseline_ms=0 excitation_ms=") + duration + " recovery_ms=0\n");
        TEST_ASSERT_TRUE(result.status == DebugParseStatus::INVALID_ARGUMENTS);
    }
    const auto result = parse("START_MOTION_TEST profile=STEP velocity=0.1 steering=0 "
        "baseline_ms=4294967295 excitation_ms=0 recovery_ms=0\n");
    TEST_ASSERT_TRUE(result.status == DebugParseStatus::OK);
    TEST_ASSERT_EQUAL_UINT32(UINT32_MAX, result.motionStep.baselineMs);
}

void test_float_syntax_and_finiteness()
{
    const char* invalid[] = {"nan", "inf", "1e999", "0x1p0", "1.0x", "1,2", "1e", ".", "--1", "\t1"};
    for (const auto* value : invalid)
    {
        const auto result = parse(std::string("START_MOTION_TEST profile=STEP velocity=") + value +
            " steering=0 baseline_ms=0 excitation_ms=100 recovery_ms=0\n");
        TEST_ASSERT_TRUE(result.status == DebugParseStatus::INVALID_ARGUMENTS);
    }
}

void test_abort_and_set_params_remain_distinct()
{
    const auto abort = parse("ABORT_MOTION_TEST\n");
    TEST_ASSERT_TRUE(abort.status == DebugParseStatus::OK);
    TEST_ASSERT_TRUE(abort.type == DebugCommand::ABORT_MOTION_TEST);
    TEST_ASSERT_TRUE(parse("ABORT_MOTION_TEST extra\n").status ==
        DebugParseStatus::INVALID_ARGUMENTS);
    const auto params = parse("SET_PARAMS kpBalance=12.5\n");
    TEST_ASSERT_TRUE(params.status == DebugParseStatus::OK);
    TEST_ASSERT_EQUAL_FLOAT(12.5f, params.params.kpBalance);
    TEST_ASSERT_TRUE(parse("SET_PARAMS velocity=0.1\n").status ==
        DebugParseStatus::INVALID_ARGUMENTS);
}

void test_capture_flag_is_explicit_optional_and_strict()
{
    const std::string fields = " profile=STEP velocity=0.1 steering=0"
        " baseline_ms=0 excitation_ms=100 recovery_ms=0";
    const auto enabled = parse("START_MOTION_TEST capture=1" + fields + "\n");
    TEST_ASSERT_TRUE(enabled.status == DebugParseStatus::OK);
    TEST_ASSERT_TRUE(enabled.captureFlight);
    TEST_ASSERT_EQUAL_UINT32(100, enabled.motionStep.excitationMs);
    const auto disabled = parse("START_MOTION_TEST" + fields + " capture=0\n");
    TEST_ASSERT_TRUE(disabled.status == DebugParseStatus::OK);
    TEST_ASSERT_FALSE(disabled.captureFlight);

    const char* invalid[] = {" capture=", " capture=2", " capture=true",
        " capture=01", " capture=1 capture=1", " capture=1 capture=0"};
    for (const auto* flag : invalid)
    {
        const auto result = parse("START_MOTION_TEST" + fields + flag + "\n");
        TEST_ASSERT_TRUE(result.status == DebugParseStatus::INVALID_ARGUMENTS);
        TEST_ASSERT_FALSE(result.captureFlight);
        TEST_ASSERT_EQUAL_UINT32(0, result.motionStep.excitationMs);
    }
    const auto incomplete = parse("START_MOTION_TEST profile=STEP capture=1\n");
    TEST_ASSERT_TRUE(incomplete.status == DebugParseStatus::INVALID_ARGUMENTS);
    TEST_ASSERT_FALSE(incomplete.captureFlight);
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_complete_step_and_order_independence);
    RUN_TEST(test_missing_duplicate_unknown_and_malformed_fields);
    RUN_TEST(test_profile_discriminator_is_required_and_exact);
    RUN_TEST(test_duration_syntax_and_uint32_overflow);
    RUN_TEST(test_float_syntax_and_finiteness);
    RUN_TEST(test_abort_and_set_params_remain_distinct);
    RUN_TEST(test_capture_flag_is_explicit_optional_and_strict);
    return UNITY_END();
}
