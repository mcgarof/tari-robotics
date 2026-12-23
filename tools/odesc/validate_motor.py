#!/usr/bin/env python3
"""First low-speed, unloaded, single-axis TARI ODESC validation (LiPo only).

Dry run by default. Requires verified saved calibration, appropriate DC fuse,
cell monitoring, a secured robot with free wheels, a connected brake resistor,
isolated command sources and accessible hardware power cut-off. The USB
watchdog and software limits are not independent hardware safety mechanisms.

The temporary controller settings and watchdog are restored only after IDLE
has been observed. No configuration save, closed-loop startup or auto-retry.
"""

import argparse
import csv
from contextlib import contextmanager
from dataclasses import dataclass
import math
import sys
import time

from calibrate import check_errors, check_saved_calibration, request_idle
from configure import (
    IDLE, LIPO6S, Setting, equal, get_property, require_idle,
)
from feedback_profile import feedback_settings, require_characterized_current_sensing

CLOSED_LOOP = 8
VELOCITY_CONTROL = 2
VEL_RAMP = 2
TARGET_SPEED = 0.2  # turn/s
VELOCITY_LIMIT = 0.5  # turn/s
RAMP_RATE = 0.2  # turn/s^2
PHASE_LIMIT = 1.0  # A
DEFAULT_STATIONARY_IQ = 0.4  # A, nominal proportional demand at full target and zero speed
STATIONARY_IQ_CHOICES = (0.4, 0.6, 0.8)  # A, explicit operator-selected trials
DC_LIMIT = 2.0  # A
WATCHDOG_TIMEOUT = 0.5  # s
START_TIMEOUT = 2.0  # s
RUN_SECONDS = 3.0
SETTLE_SECONDS = 2.0
POLL_SECONDS = 0.05
TRACE_CAPACITY = 160  # More than the maximum nominal 7 s / 50 ms samples.


@dataclass(frozen=True)
class MotionSample:
    elapsed_s: float
    phase: str
    vel_setpoint: float
    vel_estimate: float
    iq_setpoint: float
    iq_measured: float
    id_measured: float
    hall_delta: int


@dataclass
class MotionResult:
    start_count: int
    end_count: int
    peak_speed: float = 0.0
    peak_current: float = 0.0
    trace: list[MotionSample] | None = None

    @property
    def delta_count(self) -> int:
        return self.end_count - self.start_count


def temporary_settings(
    index: int, torque_constant: float,
    stationary_iq: float = DEFAULT_STATIONARY_IQ,
) -> tuple[Setting, ...]:
    if stationary_iq not in STATIONARY_IQ_CHOICES:
        raise ValueError("Unsupported nominal stationary Iq request.")
    if not math.isfinite(torque_constant) or torque_constant <= 0:
        raise RuntimeError("Invalid configured torque constant.")
    prefix = f"axis{index}"
    controller = f"{prefix}.controller.config"
    motor = f"{prefix}.motor.config"
    return (
        Setting(f"{motor}.current_lim", PHASE_LIMIT),
        Setting(f"{motor}.current_lim_margin", 1.0),
        # This limits the controller's internal torque command using its
        # configured scaling; it is not a calibrated physical torque limit.
        Setting(f"{motor}.torque_lim", torque_constant * PHASE_LIMIT),
        # Use the same profile during validation and post-commissioning setup.
        *feedback_settings(index),
        Setting(f"{controller}.control_mode", VELOCITY_CONTROL),
        Setting(f"{controller}.input_mode", VEL_RAMP),
        Setting(f"{controller}.vel_ramp_rate", RAMP_RATE),
        # With zero integrator and feed-forward, Iq ~= Kp * speed_error / Kt.
        # Expose nominal Iq at zero speed, not raw gain or a new current limit.
        Setting(f"{controller}.vel_gain",
                stationary_iq * torque_constant / TARGET_SPEED),
        Setting(f"{controller}.vel_integrator_gain", 0.0),
        Setting(f"{controller}.enable_vel_limit", True),
        Setting(f"{controller}.vel_limit", VELOCITY_LIMIT),
        Setting(f"{controller}.enable_overspeed_error", True),
        Setting(f"{controller}.vel_limit_tolerance", 1.2),
        Setting(f"{prefix}.config.watchdog_timeout", WATCHDOG_TIMEOUT),
        # Enable the watchdog separately, after the zero setpoints and feed.
        Setting(f"{prefix}.config.enable_watchdog", True),
    )


def check_stationary_iq(axis, stationary_iq: float) -> None:
    if stationary_iq not in STATIONARY_IQ_CHOICES:
        raise ValueError("Unsupported nominal stationary Iq request.")
    if stationary_iq > DEFAULT_STATIONARY_IQ:
        # Higher demand is only permitted with the characterized current-sense
        # hardware configuration. This does not increase any protection limit.
        require_characterized_current_sensing(axis)


def check_ready(device, index: int):
    axis = check_saved_calibration(device, index, LIPO6S)
    if not 0 < device.config.dc_max_positive_current <= DC_LIMIT:
        raise RuntimeError("Motion test requires a DC current limit of at most 2 A.")
    if axis.config.enable_watchdog:
        raise RuntimeError("Unexpected existing watchdog configuration.")
    if not callable(axis.watchdog_feed):
        raise RuntimeError("Firmware watchdog feed unavailable.")
    speed = float(axis.encoder.vel_estimate)
    if not math.isfinite(speed) or abs(speed) > 0.05:
        raise RuntimeError("Selected wheel is not stationary.")
    # Resolve these APIs before changing any settings.
    float(axis.controller.input_vel)
    float(axis.controller.input_torque)
    float(axis.motor.current_control.Iq_measured)
    float(axis.motor.current_control.Id_measured)
    int(axis.encoder.shadow_count)
    return axis


def snapshot(device, settings: tuple[Setting, ...]) -> list[Setting]:
    result = []
    for setting in settings:
        owner, name = get_property(device, setting.path)
        actual = getattr(owner, name)
        print(f"{setting.path}: {actual} -> {setting.value}")
        result.append(Setting(setting.path, actual))
    return result


def write_setting(device, setting: Setting) -> None:
    require_idle(device)
    owner, name = get_property(device, setting.path)
    if not equal(getattr(owner, name), setting.value):
        setattr(owner, name, setting.value)
    if not equal(getattr(owner, name), setting.value):
        raise RuntimeError(f"Readback mismatch: {setting.path}")


def check_trace_api(axis) -> None:
    # Verify optional firmware endpoints before any motion/configuration writes.
    float(axis.controller.vel_setpoint)
    float(axis.motor.current_control.Iq_setpoint)


def check_sample(
    device, axis, other, result: MotionResult, direction: int,
    *, phase: str, elapsed_s: float,
) -> tuple[float, float, float]:
    axis.watchdog_feed()
    check_errors(device)
    if other.current_state != IDLE:
        raise RuntimeError("Unselected axis is no longer IDLE.")
    if not LIPO6S.bus_min < device.vbus_voltage < LIPO6S.bus_max:
        raise RuntimeError("Bus voltage outside commissioning window.")
    velocity = float(axis.encoder.vel_estimate)
    iq = float(axis.motor.current_control.Iq_measured)
    id_current = float(axis.motor.current_control.Id_measured)
    current = math.hypot(iq, id_current)
    if not math.isfinite(velocity) or not math.isfinite(current):
        raise RuntimeError("Invalid motion feedback.")
    result.peak_speed = max(result.peak_speed, abs(velocity))
    result.peak_current = max(result.peak_current, current)
    result.end_count = int(axis.encoder.shadow_count)
    if abs(velocity) > VELOCITY_LIMIT or current > 2.0:
        raise RuntimeError("Motion/current software monitor exceeded limit.")
    if direction * result.delta_count < -2:
        raise RuntimeError("Unexpected encoder motion direction.")
    if result.trace is not None and len(result.trace) < TRACE_CAPACITY:
        # Additional USB reads happen only after the safety checks. No file
        # writes or terminal output while the axis is energized.
        vel_setpoint = float(axis.controller.vel_setpoint)
        iq_setpoint = float(axis.motor.current_control.Iq_setpoint)
        if not math.isfinite(vel_setpoint) or not math.isfinite(iq_setpoint):
            raise RuntimeError("Invalid trace setpoint.")
        result.trace.append(MotionSample(
            elapsed_s, phase, vel_setpoint, velocity,
            iq_setpoint, iq, id_current, result.delta_count,
        ))
    return velocity, iq, id_current


@contextmanager
def motion_session(device, axis, settings, *, clock=time.monotonic, sleep=time.sleep):
    """Guard a single motion experiment; restore settings only after verified IDLE."""
    original = snapshot(device, settings)
    try:
        # All configuration writes occur while both motors are IDLE.
        for setting in settings[:-1]:
            write_setting(device, setting)
        axis.controller.input_vel = 0.0
        axis.controller.input_torque = 0.0
        axis.watchdog_feed()
        write_setting(device, settings[-1])
        axis.watchdog_feed()
        started = clock()
        axis.requested_state = CLOSED_LOOP
        yield started
    finally:
        # A transport error can make these writes impossible. Do not restore
        # the watchdog or declare success unless IDLE has been observed.
        zero_error = None
        try:
            axis.controller.input_vel = 0.0
            axis.controller.input_torque = 0.0
        except (Exception, KeyboardInterrupt) as error:
            zero_error = error
        try:
            request_idle(axis, clock=clock, sleep=sleep)
        except (Exception, KeyboardInterrupt) as stop_error:
            raise RuntimeError(
                f"STOP NOT VERIFIED ({stop_error}); use hardware power cut-off."
            ) from stop_error
        try:
            for setting in reversed(original):
                write_setting(device, setting)
        except (Exception, KeyboardInterrupt) as restore_error:
            raise RuntimeError(
                f"IDLE observed, temporary settings restoration incomplete ({restore_error})."
            ) from restore_error
        if zero_error is not None:
            raise RuntimeError(
                f"IDLE observed, but zero setpoint write failed ({zero_error})."
            ) from zero_error


def run_validation(
    device, index: int, direction: int, *,
    clock=time.monotonic, sleep=time.sleep, trace: bool = False,
    stationary_iq: float = DEFAULT_STATIONARY_IQ,
) -> MotionResult:
    if direction not in (-1, 1):
        raise ValueError("Direction must be +1 or -1.")
    axis = check_ready(device, index)
    check_stationary_iq(axis, stationary_iq)
    if trace:
        check_trace_api(axis)
    other = (device.axis1, device.axis0)[index]
    settings = temporary_settings(index, axis.motor.config.torque_constant, stationary_iq)
    start_count = int(axis.encoder.shadow_count)
    result = MotionResult(start_count, start_count, trace=[] if trace else None)
    with motion_session(device, axis, settings, clock=clock, sleep=sleep) as started:
        deadline = clock() + START_TIMEOUT
        while clock() < deadline:
            check_sample(
                device, axis, other, result, direction,
                phase="entry", elapsed_s=clock() - started,
            )
            if axis.current_state == CLOSED_LOOP:
                break
            if axis.current_state != IDLE:
                raise RuntimeError(f"Unexpected state {axis.current_state}.")
            sleep(POLL_SECONDS)
        else:
            raise RuntimeError("Closed loop entry timed out.")

        axis.controller.input_vel = direction * TARGET_SPEED
        deadline = clock() + RUN_SECONDS
        while clock() < deadline:
            check_sample(
                device, axis, other, result, direction,
                phase="run", elapsed_s=clock() - started,
            )
            if axis.current_state != CLOSED_LOOP:
                raise RuntimeError("Closed loop exited during validation.")
            sleep(POLL_SECONDS)

        axis.controller.input_vel = 0.0
        deadline = clock() + SETTLE_SECONDS
        while clock() < deadline:
            check_sample(
                device, axis, other, result, direction,
                phase="settle", elapsed_s=clock() - started,
            )
            if axis.current_state != CLOSED_LOOP:
                raise RuntimeError("Closed loop exited during stop.")
            # Allow sufficient time for the configured velocity ramp.
            if deadline - clock() <= 0.5 and abs(axis.encoder.vel_estimate) <= 0.05:
                break
            sleep(POLL_SECONDS)
        else:
            raise RuntimeError("Wheel did not settle within stop window.")
    check_errors(device)
    return result


def print_trace(result: MotionResult) -> None:
    if result.trace is None:
        return
    print("--- Motion trace (non-atomic USB samples) ---")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow((
        "elapsed_s", "phase", "vel_setpoint_turn_s", "vel_estimate_turn_s",
        "iq_setpoint_a", "iq_measured_a", "id_measured_a", "hall_delta",
    ))
    for sample in result.trace:
        writer.writerow((
            f"{sample.elapsed_s:.4f}", sample.phase,
            f"{sample.vel_setpoint:.5g}", f"{sample.vel_estimate:.5g}",
            f"{sample.iq_setpoint:.5g}", f"{sample.iq_measured:.5g}",
            f"{sample.id_measured:.5g}", sample.hall_delta,
        ))
    print(f"Trace samples: {len(result.trace)}")
    if len(result.trace) >= TRACE_CAPACITY:
        print("Trace capacity reached; remaining samples not recorded.")
    print("--- End motion trace ---")


def report_idle_faults(device) -> None:
    # Never delay the stop path to collect additional diagnostic reads.
    try:
        require_idle(device)
    except Exception as error:
        print(f"Post-stop diagnostics unavailable: {error}", file=sys.stderr)
        return
    try:
        check_errors(device, collect_all=True)
    except Exception as error:
        print(f"Post-stop diagnostics: {error}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axis", type=int, choices=(0, 1), required=True)
    parser.add_argument("--direction", type=int, choices=(-1, 1), default=1)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--stationary-iq", type=float, choices=STATIONARY_IQ_CHOICES,
                        default=DEFAULT_STATIONARY_IQ,
                        help="Nominal Iq demand at zero estimated speed and full target (A); "
                             "does not change current limit.")
    parser.add_argument("--trace", action="store_true",
                        help="Print a bounded motion trace after verified IDLE.")
    args = parser.parse_args()
    device = None
    try:
        import odrive

        device = odrive.find_any(timeout=10)
        axis = check_ready(device, args.axis)
        check_stationary_iq(axis, args.stationary_iq)
        if args.trace:
            check_trace_api(axis)
        print(f"Selected axis: {args.axis}; bus: {device.vbus_voltage:.2f} V")
        print(f"Target: {args.direction * TARGET_SPEED} turn/s for {RUN_SECONDS} s")
        print(f"Configured torque constant (not independently validated): "
              f"{axis.motor.config.torque_constant}")
        print(f"Nominal stationary Iq demand: {args.stationary_iq:.3g} A "
              f"(phase current limit remains {PHASE_LIMIT:.3g} A)")
        print("Temporary settings:")
        snapshot(device, temporary_settings(
            args.axis, axis.motor.config.torque_constant, args.stationary_iq,
        ))
        if not args.execute:
            print("DRY RUN. No settings changed and no state requested.")
            return 0
        if not sys.stdin.isatty():
            raise RuntimeError("Execution requires an interactive terminal.")
        print(LIPO6S.operator_checks)
        print("Confirm backup, brake resistor, hardware cut-off, secured robot, "
              "free wheels and isolated command sources. Keep clear of the wheel.")
        confirmation = f"VALIDATE AXIS {args.axis}"
        if input(f"Type {confirmation} to proceed: ") != confirmation:
            print("Cancelled. No state requested.")
            return 1
        result = run_validation(
            device, args.axis, args.direction, trace=args.trace,
            stationary_iq=args.stationary_iq,
        )
        print("Axis observed IDLE; temporary configuration restored.")
        print(f"Hall count delta: {result.delta_count}")
        print(f"Peak speed: {result.peak_speed:.3g} turn/s")
        print(f"Peak measured current magnitude: {result.peak_current:.3g} A")
        print_trace(result)
        if args.direction * result.delta_count < 3:
            print("INCONCLUSIVE: insufficient movement. Review without auto-increasing gains.")
            return 2
        print("MOTION OBSERVED. Direction and low-speed response require operator review.")
        print("No configuration saved.")
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Verify axis state and hardware safety.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Validation stopped: {error}", file=sys.stderr)
        if device is not None:
            report_idle_faults(device)
        print("Check axis state, power and temporary settings before any retry.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
