#pragma once

#include "BalanceController.h"
#include "MotionCommandValidator.h"
#include <cstdint>

struct MotionStepConfig
{
    MotionCommand target;
    uint32_t baselineMs;
    uint32_t excitationMs;
    uint32_t recoveryMs;
};

enum class MotionStepPhase : uint8_t
{
    INVALID,
    BASELINE,
    EXCITATION,
    RECOVERY,
    COMPLETE
};

struct MotionStepSample
{
    MotionStepPhase phase;
    MotionCommand command;
};

// A time-to-reference mapping, not an experiment runner.
// Construction validates the complete profile once; sampling is read-only.
class MotionStepProfile
{
public:
    // Explicit invalid profile before an experiment is configured.
    MotionStepProfile() = default;

    MotionStepProfile(
        const MotionStepConfig& config,
        const MotionCommandLimits& limits,
        uint32_t maxDurationMs)
        : config_(config)
    {
        // Widen before addition so malformed durations cannot wrap the sum.
        const uint64_t durationMs =
            static_cast<uint64_t>(config.baselineMs) +
            config.excitationMs + config.recoveryMs;

        const MotionCommandValidator validator(limits);
        if (config.excitationMs == 0 ||
            durationMs > maxDurationMs ||
            !validator.valid(config.target.velocity, config.target.steering))
        {
            return;
        }

        excitationEndMs_ = config.baselineMs + config.excitationMs;
        durationMs_ = static_cast<uint32_t>(durationMs);
        valid_ = true;
    }

    bool valid() const { return valid_; }

    // Zero for an invalid profile.
    uint32_t durationMs() const { return durationMs_; }

    // Elapsed time must be computed by the experiment runner.
    // Each phase occupies a half-open interval [start, end).
    MotionStepSample sample(uint32_t elapsedMs) const
    {
        if (!valid_)
            return {MotionStepPhase::INVALID, MotionCommand{}};

        if (elapsedMs < config_.baselineMs)
            return {MotionStepPhase::BASELINE, MotionCommand{}};

        if (elapsedMs < excitationEndMs_)
            return {MotionStepPhase::EXCITATION, config_.target};

        if (elapsedMs < durationMs_)
            return {MotionStepPhase::RECOVERY, MotionCommand{}};

        return {MotionStepPhase::COMPLETE, MotionCommand{}};
    }

private:
    MotionStepConfig config_{};
    uint32_t excitationEndMs_ = 0;
    uint32_t durationMs_ = 0;
    bool valid_ = false;
};
