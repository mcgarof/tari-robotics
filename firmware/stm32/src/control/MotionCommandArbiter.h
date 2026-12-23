#pragma once

#include "CommandWatchdog.h"
#include "MotionTestRunner.h"
#include "MotionSourceSelection.h"
#include <cstdint>
#include "common/EnumValue.h"

// Keep numeric wire codes and symbolic names in one list.
#define TARI_MOTION_COMMAND_OWNER_VALUES(X) \
    X(NONE, 0) \
    X(EXTERNAL_COMMAND, 1) \
    X(LOCAL_TEST, 2)

#define TARI_MOTION_COMMAND_OWNER_ENUM(name, value) name = value,
enum class MotionCommandOwner : uint8_t
{
    TARI_MOTION_COMMAND_OWNER_VALUES(TARI_MOTION_COMMAND_OWNER_ENUM)
};
#undef TARI_MOTION_COMMAND_OWNER_ENUM

#define TARI_MOTION_COMMAND_OWNER_METADATA(name, value) \
    {static_cast<uint8_t>(MotionCommandOwner::name), #name},
inline constexpr EnumValue<uint8_t> kMotionCommandOwnerValues[] = {
    TARI_MOTION_COMMAND_OWNER_VALUES(TARI_MOTION_COMMAND_OWNER_METADATA)
};
#undef TARI_MOTION_COMMAND_OWNER_METADATA
#undef TARI_MOTION_COMMAND_OWNER_VALUES

struct MotionArbitrationResult
{
    MotionCommandOwner owner;
    MotionCommand command;
    bool externalCommandFresh;
    bool externalCommandTimedOut;
};

// All calls are serialized by the caller. Observe the selector before
// admitting requests or evaluating references in the current control context.
class MotionCommandArbiter
{
public:
    MotionCommandArbiter(
        const MotionCommandLimits& limits,
        uint32_t externalTimeoutMs,
        uint32_t maxTestDurationMs)
        : validator_(limits),
          externalWatchdog_(externalTimeoutMs),
          testRunner_(limits, maxTestDurationMs)
    {
    }

    void setSelection(MotionSourceSelection selection, uint32_t nowMs)
    {
        // Unknown selector readings admit neither source.
        if (selection != MotionSourceSelection::NORMAL &&
            selection != MotionSourceSelection::TEST)
        {
            selection = MotionSourceSelection::UNAVAILABLE;
        }

        if (selection == selection_)
            return;

        externalCommand_ = {};
        externalWatchdog_.reset();
        externalExpired_ = false;

        // Revoke any running test before another source can be admitted.
        testRunner_.revokePermission(nowMs);
        selection_ = selection;
    }

    // In production, call only after packet framing, CRC and sequence checks.
    // The reference itself is validated again at this admission boundary.
    bool acceptExternalCommand(const MotionCommand& command, uint32_t nowMs)
    {
        if (selection_ != MotionSourceSelection::NORMAL ||
            !validator_.valid(command.velocity, command.steering))
        {
            return false;
        }

        externalCommand_ = command;
        externalWatchdog_.notifyCommandReceived(nowMs);
        externalExpired_ = false;
        return true;
    }

    MotionTestStartResult startTest(
        const MotionStepConfig& config,
        uint32_t nowMs,
        bool robotActive)
    {
        return testRunner_.start(config, nowMs, testPermitted(robotActive));
    }

    void abortTest(uint32_t nowMs)
    {
        testRunner_.abort(nowMs);
    }

    MotionArbitrationResult update(uint32_t nowMs, uint32_t nowUs, bool robotActive)
    {
        const MotionCommand testCommand =
            testRunner_.update(nowMs, nowUs, testPermitted(robotActive));

        if (selection_ == MotionSourceSelection::TEST &&
            testRunner_.status().state == MotionTestState::RUNNING)
        {
            return {MotionCommandOwner::LOCAL_TEST, testCommand, false, false};
        }

        if (selection_ != MotionSourceSelection::NORMAL)
            return {MotionCommandOwner::NONE, MotionCommand{}, false, false};

        const bool received = externalWatchdog_.commandReceived();
        if (received && !externalWatchdog_.commandFresh(nowMs))
        {
            // Once expiration is observed, counter rollover cannot revive
            // the old reference. Only a newly accepted command can do so.
            externalExpired_ = true;
            externalCommand_ = {};
        }

        const bool fresh = received && !externalExpired_;
        if (fresh)
            return {MotionCommandOwner::EXTERNAL_COMMAND, externalCommand_, true, false};

        return {
            MotionCommandOwner::NONE, MotionCommand{}, false, received
        };
    }

    MotionSourceSelection selection() const { return selection_; }
    MotionTestStatus testStatus() const { return testRunner_.status(); }
    uint32_t maxTestDurationMs() const { return testRunner_.maxDurationMs(); }

private:
    bool testPermitted(bool robotActive) const
    {
        return selection_ == MotionSourceSelection::TEST && robotActive;
    }

    MotionCommandValidator validator_;
    CommandWatchdog externalWatchdog_;
    MotionTestRunner testRunner_;
    MotionSourceSelection selection_ = MotionSourceSelection::UNAVAILABLE;
    MotionCommand externalCommand_{};
    bool externalExpired_ = false;
};
