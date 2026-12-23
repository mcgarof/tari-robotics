#include "MotionCommandValidator.h"

#include <cmath>

MotionCommandValidator::MotionCommandValidator(
    const MotionCommandLimits& limits)
    : limits_(limits)
{
}

bool MotionCommandValidator::valid(
    const MotionCommandProtocol::Packet& packet) const
{
    return valid(packet.velocity, packet.steering);
}

bool MotionCommandValidator::valid(float velocity, float steering) const
{
    if (!std::isfinite(velocity) || !std::isfinite(steering) ||
        !std::isfinite(limits_.maxVelocity) ||
        !std::isfinite(limits_.maxSteeringRate) ||
        limits_.maxVelocity < 0.0f || limits_.maxSteeringRate < 0.0f)
    {
        return false;
    }

    if (std::abs(velocity) > limits_.maxVelocity ||
        std::abs(steering) > limits_.maxSteeringRate)
    {
        return false;
    }

    return true;
}
