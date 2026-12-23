#include <unity.h>
#include <limits>

#include "control/MotionStepProfile.h"

namespace
{
// Synthetic limits for unit tests, not commissioning settings.
constexpr MotionCommandLimits kLimits{1.0f, 2.0f};
constexpr uint32_t kMaxDurationMs = 1000;
constexpr MotionStepConfig kConfig{{0.25f, -0.5f}, 100, 300, 200};

void assertSample(
    const MotionStepProfile& profile,
    uint32_t elapsedMs,
    MotionStepPhase phase,
    float velocity,
    float steering)
{
    const auto sample = profile.sample(elapsedMs);
    TEST_ASSERT_EQUAL_INT(
        static_cast<int>(phase), static_cast<int>(sample.phase));
    TEST_ASSERT_EQUAL_FLOAT(velocity, sample.command.velocity);
    TEST_ASSERT_EQUAL_FLOAT(steering, sample.command.steering);
}

void assertInvalid(
    const MotionStepConfig& config,
    const MotionCommandLimits& limits = kLimits,
    uint32_t maxDurationMs = kMaxDurationMs)
{
    const MotionStepProfile profile(config, limits, maxDurationMs);
    TEST_ASSERT_FALSE(profile.valid());
    TEST_ASSERT_EQUAL_UINT32(0, profile.durationMs());
    assertSample(profile, 0, MotionStepPhase::INVALID, 0.0f, 0.0f);
    assertSample(profile, 150, MotionStepPhase::INVALID, 0.0f, 0.0f);
}
}

void setUp() {}
void tearDown() {}

void test_phase_boundaries()
{
    const MotionStepProfile profile(kConfig, kLimits, kMaxDurationMs);
    TEST_ASSERT_TRUE(profile.valid());
    TEST_ASSERT_EQUAL_UINT32(600, profile.durationMs());

    assertSample(profile, 0, MotionStepPhase::BASELINE, 0.0f, 0.0f);
    assertSample(profile, 99, MotionStepPhase::BASELINE, 0.0f, 0.0f);
    assertSample(profile, 100, MotionStepPhase::EXCITATION, 0.25f, -0.5f);
    assertSample(profile, 399, MotionStepPhase::EXCITATION, 0.25f, -0.5f);
    assertSample(profile, 400, MotionStepPhase::RECOVERY, 0.0f, 0.0f);
    assertSample(profile, 599, MotionStepPhase::RECOVERY, 0.0f, 0.0f);
    assertSample(profile, 600, MotionStepPhase::COMPLETE, 0.0f, 0.0f);
    assertSample(profile, 601, MotionStepPhase::COMPLETE, 0.0f, 0.0f);
}

void test_sample_is_independent_of_previous_calls()
{
    const MotionStepProfile profile(kConfig, kLimits, kMaxDurationMs);
    assertSample(profile, 599, MotionStepPhase::RECOVERY, 0.0f, 0.0f);
    assertSample(profile, 101, MotionStepPhase::EXCITATION, 0.25f, -0.5f);
    assertSample(profile, 101, MotionStepPhase::EXCITATION, 0.25f, -0.5f);
    assertSample(profile, 0, MotionStepPhase::BASELINE, 0.0f, 0.0f);
    assertSample(profile, 800, MotionStepPhase::COMPLETE, 0.0f, 0.0f);
}

void test_optional_baseline_and_recovery()
{
    const MotionStepConfig config{{-0.5f, 1.0f}, 0, 1, 0};
    const MotionStepProfile profile(config, kLimits, kMaxDurationMs);
    TEST_ASSERT_TRUE(profile.valid());
    assertSample(profile, 0, MotionStepPhase::EXCITATION, -0.5f, 1.0f);
    assertSample(profile, 1, MotionStepPhase::COMPLETE, 0.0f, 0.0f);
}

void test_config_is_copied()
{
    auto config = kConfig;
    const MotionStepProfile profile(config, kLimits, kMaxDurationMs);
    config.target.velocity = 0.75f;
    config.excitationMs = 1;
    assertSample(profile, 399, MotionStepPhase::EXCITATION, 0.25f, -0.5f);
}

void test_inclusive_command_and_duration_limits()
{
    const MotionStepConfig config{{-1.0f, 2.0f}, 100, 800, 100};
    const MotionStepProfile profile(config, kLimits, kMaxDurationMs);
    TEST_ASSERT_TRUE(profile.valid());
    TEST_ASSERT_EQUAL_UINT32(kMaxDurationMs, profile.durationMs());
    assertSample(profile, 100, MotionStepPhase::EXCITATION, -1.0f, 2.0f);
}

void test_zero_excitation_and_duration_limit()
{
    auto config = kConfig;
    config.excitationMs = 0;
    assertInvalid(config);
    config.excitationMs = 701;
    assertInvalid(config);
    assertInvalid(kConfig, kLimits, 0);
}

void test_duration_overflow_rejected()
{
    const auto max = std::numeric_limits<uint32_t>::max();
    const MotionStepConfig config{{0.25f, 0.5f}, max, 1, 0};
    assertInvalid(config, kLimits, max);
    const MotionStepConfig recoveryOverflow{{0.25f, 0.5f}, 1, 1, max};
    assertInvalid(recoveryOverflow, kLimits, max);
}

void test_target_out_of_range()
{
    auto config = kConfig;
    config.target.velocity = 1.01f;
    assertInvalid(config);
    config = kConfig;
    config.target.steering = -2.01f;
    assertInvalid(config);
}

void test_non_finite_target()
{
    auto config = kConfig;
    config.target.velocity = std::numeric_limits<float>::quiet_NaN();
    assertInvalid(config);
    config = kConfig;
    config.target.steering = std::numeric_limits<float>::infinity();
    assertInvalid(config);
}

void test_invalid_limits()
{
    assertInvalid(kConfig, {-1.0f, 2.0f});
    assertInvalid(kConfig, {1.0f, -2.0f});
    assertInvalid(kConfig, {1.0f, std::numeric_limits<float>::quiet_NaN()});
    assertInvalid(kConfig, {std::numeric_limits<float>::infinity(), 2.0f});
}

void test_external_validator_uses_shared_reference_validation()
{
    MotionCommandValidator validator(kLimits);
    MotionCommandProtocol::Packet packet{};
    packet.velocity = kLimits.maxVelocity;
    packet.steering = -kLimits.maxSteeringRate;
    TEST_ASSERT_TRUE(validator.valid(packet));
    TEST_ASSERT_TRUE(validator.valid(packet.velocity, packet.steering));
    packet.steering = -2.01f;
    TEST_ASSERT_FALSE(validator.valid(packet));
    TEST_ASSERT_FALSE(validator.valid(packet.velocity, packet.steering));
    packet.steering = std::numeric_limits<float>::quiet_NaN();
    TEST_ASSERT_FALSE(validator.valid(packet));
    TEST_ASSERT_FALSE(validator.valid(packet.velocity, packet.steering));
}

int main()
{
    UNITY_BEGIN();
    RUN_TEST(test_phase_boundaries);
    RUN_TEST(test_sample_is_independent_of_previous_calls);
    RUN_TEST(test_optional_baseline_and_recovery);
    RUN_TEST(test_config_is_copied);
    RUN_TEST(test_inclusive_command_and_duration_limits);
    RUN_TEST(test_zero_excitation_and_duration_limit);
    RUN_TEST(test_duration_overflow_rejected);
    RUN_TEST(test_target_out_of_range);
    RUN_TEST(test_non_finite_target);
    RUN_TEST(test_invalid_limits);
    RUN_TEST(test_external_validator_uses_shared_reference_validation);
    return UNITY_END();
}
