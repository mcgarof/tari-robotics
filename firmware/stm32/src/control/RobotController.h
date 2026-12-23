#pragma once

#include "BalanceController.h"
#include "../safety/SafetyManager.h"
#include "ActuatorCommand.h"
#include <cstdint>

class RobotController
{
public:
    explicit RobotController(const ControlParams& controlParams);

    ActuatorCommand update(
        const RobotState& state,
        const MotionCommand& command,
        const SafetyStatus& safetyStatus,
        float dt);

    // Resolve the reference after the current cycle's safety transition.
    // The provider is called exactly once, even outside ACTIVE, so it can
    // observe permission loss. It must be bounded and non-blocking.
    template <typename CommandProvider>
    ActuatorCommand updateWithCommandProvider(
        const RobotState& state,
        const SafetyStatus& safetyStatus,
        float dt,
        CommandProvider&& provider)
    {
        const RobotMode currentMode = safetyManager_.update(safetyStatus);
        const MotionCommand command = provider(currentMode);
        return computeActuatorCommand(state, command, currentMode, dt);
    }

    RobotMode mode() const;
    bool enableReleaseRequired() const { return safetyManager_.enableReleaseRequired(); }

    void reset();

    const ControlDiagnostics& diagnostics() const;

    bool setControlParams(const ControlParams& params);
    bool updateControlParams(
    const ControlParams& requested, uint16_t mask);
    const ControlParams& controlParams() const;

private:
    ActuatorCommand computeActuatorCommand(
        const RobotState& state,
        const MotionCommand& command,
        RobotMode currentMode,
        float dt);

    SafetyManager safetyManager_;
    BalanceController balanceController_;

    RobotMode previousMode_ = RobotMode::BOOT;
};
