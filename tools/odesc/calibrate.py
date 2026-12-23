#!/usr/bin/env python3
"""TARI ODESC 0.5.1: single-axis staged motor and Hall encoder calibration.

Default: inspect the staged commissioning profile without requesting motion.
Execution requires a suitably protected supply (and cell monitoring for LiPo),
an accessible hardware power cut-off, secured robot with free wheels, and
isolation from external command sources. Both stages can produce rotor movement; encoder calibration intentionally rotates the wheel.
Do not use the script as a substitute for these hardware precautions.

No closed loop, configuration save or auto-retry.
"""

import argparse
from dataclasses import dataclass
import math
import sys
import time

from configure import (
    LIPO6S,
    POWER_PROFILES,
    PowerProfile,
    IDLE,
    configuration,
    equal,
    get_property,
    preflight,
    require_idle,
)

MOTOR_CALIBRATION = 4
ENCODER_OFFSET_CALIBRATION = 7
HALL_COUNT_TOLERANCE = 2
START_TIMEOUT = 5.0
CALIBRATION_TIMEOUT = 30.0
STOP_TIMEOUT = 3.0
POLL_INTERVAL = 0.05


@dataclass(frozen=True)
class MotorCalibrationResult:
    phase_resistance: float
    phase_inductance: float


@dataclass(frozen=True)
class EncoderCalibrationResult:
    offset: int
    offset_float: float
    direction: int
    scan_response: float


def check_errors(device, *, collect_all: bool = False) -> None:
    # Fail fast in active control loops. Full diagnostics are read in IDLE.
    errors = []
    for index, axis in enumerate((device.axis0, device.axis1)):
        for name, source in (
            ("axis", axis),
            ("motor", axis.motor),
            ("encoder", axis.encoder),
            ("controller", axis.controller),
        ):
            error = int(source.error)
            if error:
                message = f"Axis {index} {name} error: 0x{error:X}"
                if not collect_all:
                    raise RuntimeError(message)
                errors.append(message)
    if errors:
        raise RuntimeError("; ".join(errors))


def check_profile(
    device, index: int, profile: PowerProfile = LIPO6S, *, stage: str = "motor",
):
    preflight(device, index, profile)
    check_errors(device)
    for setting in configuration(index, device.config.dc_max_positive_current, profile):
        owner, name = get_property(device, setting.path)
        actual = getattr(owner, name)
        if not equal(actual, setting.value):
            raise RuntimeError(
                f"Commissioning profile mismatch: {setting.path} "
                f"is {actual}, expected {setting.value}."
            )
    axis = (device.axis0, device.axis1)[index]
    if stage == "motor":
        if axis.motor.is_calibrated:
            raise RuntimeError("Motor is already calibrated in RAM; review results first.")
    elif stage == "encoder":
        if not axis.motor.is_calibrated:
            raise RuntimeError("Electrical motor calibration is required first.")
        read_result(axis)
        if axis.encoder.is_ready:
            raise RuntimeError("Encoder is already ready; review results first.")
    else:
        raise ValueError(f"Unknown calibration stage: {stage}")
    return axis


def check_saved_calibration(device, index: int, profile: PowerProfile = LIPO6S):
    """Read-only gate for operations on an already commissioned axis."""
    preflight(device, index, profile, require_uncalibrated=False)
    check_errors(device)
    for setting in configuration(index, device.config.dc_max_positive_current, profile):
        owner, name = get_property(device, setting.path)
        if not equal(getattr(owner, name), setting.value):
            raise RuntimeError(f"Commissioning profile mismatch: {setting.path}")
    axis = (device.axis0, device.axis1)[index]
    if not (
        axis.motor.is_calibrated and axis.motor.config.pre_calibrated
        and axis.encoder.is_ready and axis.encoder.config.pre_calibrated
        and axis.motor.config.direction in (-1, 1)
    ):
        raise RuntimeError("Saved motor and encoder calibration required.")
    read_result(axis)
    return axis


def read_result(axis) -> MotorCalibrationResult:
    result = MotorCalibrationResult(
        float(axis.motor.config.phase_resistance),
        float(axis.motor.config.phase_inductance),
    )
    if not (
        math.isfinite(result.phase_resistance)
        and result.phase_resistance > 0
        and math.isfinite(result.phase_inductance)
        and result.phase_inductance > 0
    ):
        raise RuntimeError("Calibration returned invalid electrical parameters.")
    return result


def read_encoder_result(axis) -> EncoderCalibrationResult:
    result = EncoderCalibrationResult(
        int(axis.encoder.config.offset),
        float(axis.encoder.config.offset_float),
        int(axis.motor.config.direction),
        float(axis.encoder.calib_scan_response),
    )
    if (
        result.direction not in (-1, 1)
        or not math.isfinite(result.offset_float)
        or not math.isfinite(result.scan_response)
    ):
        raise RuntimeError("Encoder calibration returned invalid parameters.")
    return result


def validate_hall_delta(delta: int, cpr: int) -> None:
    # Two counts accommodate the operator's mechanical alignment uncertainty.
    if abs(abs(delta) - cpr) > HALL_COUNT_TOLERANCE:
        raise RuntimeError(
            f"Effective Hall count mismatch: {delta} counts for one turn, "
            f"expected approximately +/-{cpr}. Verify mode and reboot."
        )


def verify_hall_turn(device, axis) -> int:
    require_idle(device)
    check_errors(device)
    input("Mark the wheel; press ENTER with the wheel stationary at the mark: ")
    start = int(axis.encoder.shadow_count)
    input("Turn slowly exactly one mechanical revolution; stop at the mark "
          "and press ENTER: ")
    require_idle(device)
    check_errors(device)
    delta = int(axis.encoder.shadow_count) - start
    validate_hall_delta(delta, axis.encoder.config.cpr)
    print(f"Effective Hall count verified: {delta} counts for one turn.")
    return delta


def request_idle(axis, *, clock=time.monotonic, sleep=time.sleep) -> None:
    """Best effort via USB, not an independent hardware safety function."""
    axis.requested_state = IDLE
    deadline = clock() + STOP_TIMEOUT
    while clock() < deadline:
        if axis.current_state == IDLE:
            return
        sleep(POLL_INTERVAL)
    raise RuntimeError("IDLE was not observed after the stop request.")


def run_stage(
    device, index: int, profile: PowerProfile, stage: str, *,
    hall_delta: int | None = None, clock=time.monotonic, sleep=time.sleep
) -> MotorCalibrationResult | EncoderCalibrationResult:
    """Request one calibration stage and require its own completion evidence."""
    axis = check_profile(device, index, profile, stage=stage)
    if stage == "motor":
        name = "Motor"
        requested_state = MOTOR_CALIBRATION
        is_complete = lambda: axis.motor.is_calibrated
        result = read_result
    else:
        if hall_delta is None:
            raise RuntimeError("Effective Hall count must be checked first.")
        validate_hall_delta(hall_delta, axis.encoder.config.cpr)
        name = "Encoder"
        requested_state = ENCODER_OFFSET_CALIBRATION
        is_complete = lambda: axis.encoder.is_ready
        result = read_encoder_result
    other = (device.axis1, device.axis0)[index]
    started = clock()
    seen_running = False
    try:
        axis.requested_state = requested_state
        while clock() - started < CALIBRATION_TIMEOUT:
            check_errors(device)
            if other.current_state != IDLE:
                raise RuntimeError("Unselected axis is no longer IDLE.")
            if not profile.bus_min < device.vbus_voltage < profile.bus_max:
                raise RuntimeError("Bus voltage left the commissioning window.")
            state = axis.current_state
            if state == requested_state:
                seen_running = True
            elif state == IDLE:
                # A short operation may complete between two polls.
                if is_complete():
                    return result(axis)
                if seen_running:
                    raise RuntimeError(f"{name} returned to IDLE without calibration.")
                if clock() - started >= START_TIMEOUT:
                    raise RuntimeError(f"{name} calibration did not start.")
            else:
                raise RuntimeError(f"Unexpected axis state: {state}.")
            sleep(POLL_INTERVAL)
        raise RuntimeError(f"{name} calibration timed out.")
    except (Exception, KeyboardInterrupt):
        try:
            request_idle(axis, clock=clock, sleep=sleep)
        except (Exception, KeyboardInterrupt) as stop_error:
            raise RuntimeError(
                f"STOP NOT VERIFIED ({stop_error}); use hardware power cut-off."
            ) from stop_error
        raise


def run_motor_calibration(
    device, index: int, profile: PowerProfile = LIPO6S, *,
    clock=time.monotonic, sleep=time.sleep
) -> MotorCalibrationResult:
    return run_stage(device, index, profile, "motor", clock=clock, sleep=sleep)


def run_encoder_calibration(
    device, index: int, profile: PowerProfile = LIPO6S, *,
    hall_delta: int, clock=time.monotonic, sleep=time.sleep
) -> EncoderCalibrationResult:
    return run_stage(device, index, profile, "encoder", hall_delta=hall_delta,
                     clock=clock, sleep=sleep)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axis", type=int, choices=(0, 1), required=True)
    parser.add_argument("--profile", choices=POWER_PROFILES, default=LIPO6S.name,
                        help="Power source profile (default: lipo6s)")
    parser.add_argument("--stage", choices=("motor", "encoder"), default="motor")
    parser.add_argument("--execute", action="store_true",
                        help="Request the selected calibration stage after confirmation")
    args = parser.parse_args()

    try:
        import odrive

        device = odrive.find_any(timeout=10)
        profile = POWER_PROFILES[args.profile]
        axis = check_profile(device, args.axis, profile, stage=args.stage)
        print(f"Power profile: {profile.name}")
        print(f"Calibration stage: {args.stage}")
        print(f"Selected axis: {args.axis}; bus: {device.vbus_voltage:.2f} V")
        print(f"Electrical calibration current: {axis.motor.config.calibration_current} A")
        print(f"Calibration voltage limit: {axis.motor.config.resistance_calib_max_voltage} V")
        if not args.execute:
            print("DRY RUN. Commissioning profile verified. No state requested.")
            return 0
        if not sys.stdin.isatty():
            raise RuntimeError("Execution requires an interactive terminal.")
        if args.stage == "motor":
            print("Electrical calibration may move the wheel.")
        else:
            print("Encoder offset calibration will rotate the wheel in both directions.")
        print(profile.operator_checks)
        print("Confirm brake resistor, power cut-off, secured robot, free wheels "
              "and isolated command sources.")
        hall_delta = None
        if args.stage == "encoder":
            hall_delta = verify_hall_turn(device, axis)
            print("Keep hands clear of the wheel before confirming.")
        confirmation = (
            f"CALIBRATE AXIS {args.axis}" if args.stage == "motor"
            else f"CALIBRATE ENCODER AXIS {args.axis}"
        )
        if input(f"Type {confirmation} to proceed: ") != confirmation:
            print("Cancelled. No state requested.")
            return 1
        if args.stage == "motor":
            result = run_motor_calibration(device, args.axis, profile)
            print("Motor electrical calibration completed; axis observed IDLE.")
            print(f"Phase resistance: {result.phase_resistance:.6g} ohm")
            print(f"Phase inductance: {result.phase_inductance:.6g} H")
            print("Review the measured values before encoder calibration.")
        else:
            result = run_encoder_calibration(
                device, args.axis, profile, hall_delta=hall_delta
            )
            print("Encoder offset calibration completed; axis observed IDLE.")
            print(f"Encoder offset: {result.offset}")
            print(f"Fractional offset: {result.offset_float:.6g}")
            print(f"Motor direction: {result.direction}")
            print(f"Encoder calibration scan response: {result.scan_response:.6g}")
            print("Review alignment before saving any calibration or enabling closed loop.")
        print("No persistent calibration flags set and no configuration saved.")
        return 0
    except KeyboardInterrupt:
        print("Interrupted. No save attempted. Verify physical safety and axis state.",
              file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Calibration stopped: {error}", file=sys.stderr)
        print("No save attempted. Verify physical safety and axis state.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
