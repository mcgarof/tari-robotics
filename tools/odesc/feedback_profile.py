"""Shared, experimentally tested Hall feedback and current-sense parameters."""

from configure import Setting, equal

HALL_ESTIMATOR_BANDWIDTH = 100.0  # rad/s
CURRENT_CONTROL_BANDWIDTH = 100.0  # rad/s
REQUESTED_CURRENT_RANGE = 25.0  # A; requires explicit save/reboot to change
EFFECTIVE_CURRENT_RANGE = 30.375  # A, observed on this ODESC hardware
CURRENT_REVERSE_GAIN = 0.0125


def feedback_settings(index: int) -> tuple[Setting, ...]:
    if index not in (0, 1):
        raise ValueError("Axis must be 0 or 1.")
    return (
        Setting(f"axis{index}.motor.config.current_control_bandwidth",
                CURRENT_CONTROL_BANDWIDTH),
        Setting(f"axis{index}.encoder.config.bandwidth",
                HALL_ESTIMATOR_BANDWIDTH),
    )


def require_characterized_current_sensing(axis) -> None:
    if not (
        equal(axis.motor.config.requested_current_range, REQUESTED_CURRENT_RANGE)
        and equal(axis.motor.current_control.max_allowed_current, EFFECTIVE_CURRENT_RANGE)
        and equal(axis.motor.phase_current_rev_gain, CURRENT_REVERSE_GAIN)
    ):
        raise RuntimeError("Operation requires verified 25 A sensing range.")
