#!/usr/bin/env python3
"""Single, current-scaled torque pulse for a validated ODESC 0.5.1 axis.

Dry run by default. Requires a secured robot with free wheels, isolated command
sources, suitable DC fuse, monitored battery, connected brake resistor, and
accessible physical power cut-off. No calibrated physical torque is implied.
No configuration save, startup motion, repeated pulses or automatic retry.
"""

import argparse
import csv
from dataclasses import dataclass
import math
import sys
import time

from calibrate import check_errors
from configure import IDLE, LIPO6S, Setting, equal, get_property
from configure_feedback import check_feedback_ready, proposed_settings
from feedback_profile import feedback_settings
from validate_motor import (
    CLOSED_LOOP, PHASE_LIMIT, POLL_SECONDS, START_TIMEOUT, VELOCITY_LIMIT,
    WATCHDOG_TIMEOUT, MotionResult, check_ready, check_sample, motion_session,
    report_idle_faults, snapshot,
)

TORQUE_CONTROL = 1
TORQUE_RAMP = 6
IQ_CHOICES = (0.4, 0.6, 0.8)  # A, explicitly selected nominal current demands
IQ_RAMP_RATE = 0.8  # A/s, scaled using the configured (not calibrated) Kt
PULSE_SECONDS = 1.2
RAMP_DOWN_SECONDS = 1.25
EARLY_SPEED_LIMIT = 0.35  # turn/s; withdraw pulse before software limit at 0.5
TRACE_CAPACITY = 100


@dataclass(frozen=True)
class TorqueSample:
    elapsed_s: float
    phase: str
    torque_ramp_setpoint: float
    velocity: float
    iq_setpoint: float
    iq_measured: float
    id_measured: float
    hall_delta: int


@dataclass
class TorqueResult:
    motion: MotionResult
    samples: list[TorqueSample]
    early_speed_stop: bool = False


def temporary_settings(index: int, torque_constant: float) -> tuple[Setting, ...]:
    if index not in (0, 1):
        raise ValueError("Axis must be 0 or 1.")
    if not math.isfinite(torque_constant) or torque_constant <= 0:
        raise RuntimeError("Invalid configured torque constant.")
    prefix = f"axis{index}"
    motor = f"{prefix}.motor.config"
    controller = f"{prefix}.controller.config"
    return (
        Setting(f"{motor}.current_lim", PHASE_LIMIT),
        Setting(f"{motor}.current_lim_margin", 1.0),
        Setting(f"{motor}.torque_lim", torque_constant * PHASE_LIMIT),
        *feedback_settings(index),
        Setting(f"{controller}.control_mode", TORQUE_CONTROL),
        Setting(f"{controller}.input_mode", TORQUE_RAMP),
        Setting(f"{controller}.torque_ramp_rate", torque_constant * IQ_RAMP_RATE),
        # Kp is used by the torque-mode velocity limiter, not to track speed.
        Setting(f"{controller}.vel_gain", 4.0 * torque_constant),
        Setting(f"{controller}.vel_integrator_gain", 0.0),
        Setting(f"{controller}.enable_current_mode_vel_limit", True),
        Setting(f"{controller}.enable_vel_limit", True),
        Setting(f"{controller}.vel_limit", VELOCITY_LIMIT),
        Setting(f"{controller}.enable_overspeed_error", True),
        Setting(f"{controller}.vel_limit_tolerance", 1.2),
        Setting(f"{controller}.anticogging.anticogging_enabled", False),
        Setting(f"{prefix}.config.watchdog_timeout", WATCHDOG_TIMEOUT),
        Setting(f"{prefix}.config.enable_watchdog", True),
    )


def check_torque_ready(device, index: int, iq: float):
    if iq not in IQ_CHOICES:
        raise ValueError("Unsupported nominal Iq demand.")
    check_feedback_ready(device)
    for setting in proposed_settings():
        owner, name = get_property(device, setting.path)
        if not equal(getattr(owner, name), setting.value):
            raise RuntimeError(f"Feedback profile not consolidated: {setting.path}")
    axis = check_ready(device, index)
    # Resolve the trace endpoints and all settings during dry run, before writes.
    float(axis.controller.torque_setpoint)
    float(axis.motor.current_control.Iq_setpoint)
    return axis


def sample_torque(device, axis, other, result, direction, phase, elapsed_s):
    velocity, iq, id_current = check_sample(
        device, axis, other, result.motion, direction,
        phase=phase, elapsed_s=elapsed_s,
    )
    torque = float(axis.controller.torque_setpoint)
    iq_ref = float(axis.motor.current_control.Iq_setpoint)
    if not math.isfinite(torque) or not math.isfinite(iq_ref):
        raise RuntimeError("Invalid torque feedback.")
    if len(result.samples) < TRACE_CAPACITY:
        result.samples.append(TorqueSample(
            elapsed_s, phase, torque, velocity, iq_ref, iq, id_current,
            result.motion.delta_count,
        ))
    return velocity, torque


def run_torque_validation(
    device, index: int, direction: int, iq: float, *,
    clock=time.monotonic, sleep=time.sleep,
) -> TorqueResult:
    if direction not in (-1, 1):
        raise ValueError("Direction must be +1 or -1.")
    axis = check_torque_ready(device, index, iq)
    kt = float(axis.motor.config.torque_constant)
    settings = temporary_settings(index, kt)
    other = (device.axis1, device.axis0)[index]
    initial_count = int(axis.encoder.shadow_count)
    result = TorqueResult(MotionResult(initial_count, initial_count), [])
    with motion_session(device, axis, settings, clock=clock, sleep=sleep) as started:
        deadline = clock() + START_TIMEOUT
        while clock() < deadline:
            velocity, torque = sample_torque(
                device, axis, other, result, direction, "entry", clock() - started,
            )
            state = axis.current_state
            if state == CLOSED_LOOP and abs(torque) <= 0.05 * kt and abs(velocity) <= 0.05:
                break
            if state not in (IDLE, CLOSED_LOOP):
                raise RuntimeError(f"Unexpected state {state}.")
            sleep(POLL_SECONDS)
        else:
            raise RuntimeError("Zero-torque closed loop entry timed out.")

        # A single finite pulse. Kt is merely the current scaling in this test.
        axis.controller.input_torque = direction * iq * kt
        deadline = clock() + PULSE_SECONDS
        while clock() < deadline:
            velocity, _ = sample_torque(
                device, axis, other, result, direction, "pulse", clock() - started,
            )
            if axis.current_state != CLOSED_LOOP:
                raise RuntimeError("Closed loop exited during torque pulse.")
            if abs(velocity) >= EARLY_SPEED_LIMIT:
                result.early_speed_stop = True
                break
            sleep(POLL_SECONDS)

        # Early speed exit goes directly through the IDLE cleanup: waiting for
        # a ramp to finish could continue accelerating the unloaded wheel.
        if not result.early_speed_stop:
            axis.controller.input_torque = 0.0
            deadline = clock() + RAMP_DOWN_SECONDS
            while clock() < deadline:
                velocity, torque = sample_torque(
                    device, axis, other, result, direction, "ramp_down", clock() - started,
                )
                if axis.current_state != CLOSED_LOOP:
                    raise RuntimeError("Closed loop exited during torque ramp down.")
                if abs(velocity) >= EARLY_SPEED_LIMIT:
                    result.early_speed_stop = True
                    break
                if abs(torque) <= 0.05 * kt:
                    break
                sleep(POLL_SECONDS)
            else:
                raise RuntimeError("Torque ramp did not reach near-zero within stop window.")
    check_errors(device)
    return result


def print_result(result: TorqueResult) -> None:
    print("Axis observed IDLE; temporary configuration restored.")
    print("IDLE removes drive torque; wheel may coast. Keep clear until stationary.")
    print(f"Hall count delta: {result.motion.delta_count}")
    print(f"Peak speed: {result.motion.peak_speed:.3g} turn/s")
    print(f"Peak measured current magnitude: {result.motion.peak_current:.3g} A")
    print(f"Pulse ended: {'early speed threshold' if result.early_speed_stop else 'time limit'}")
    print("--- Torque trace (non-atomic USB samples) ---")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow((
        "elapsed_s", "phase", "torque_ramp_setpoint_internal",
        "vel_estimate_turn_s", "iq_setpoint_a", "iq_measured_a", "id_measured_a",
        "hall_delta",
    ))
    for sample in result.samples:
        writer.writerow((
            f"{sample.elapsed_s:.4f}", sample.phase, f"{sample.torque_ramp_setpoint:.5g}",
            f"{sample.velocity:.5g}", f"{sample.iq_setpoint:.5g}",
            f"{sample.iq_measured:.5g}", f"{sample.id_measured:.5g}", sample.hall_delta,
        ))
    print(f"Trace samples: {len(result.samples)}")
    if len(result.samples) >= TRACE_CAPACITY:
        print("Trace capacity reached; remaining samples not recorded.")
    print("--- End torque trace ---")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axis", type=int, choices=(0, 1), required=True)
    parser.add_argument("--direction", type=int, choices=(-1, 1), default=1)
    parser.add_argument("--iq", type=float, choices=IQ_CHOICES, default=0.4,
                        help="Nominal current-scaled torque demand in A, not physical torque.")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    device = None
    try:
        import odrive

        device = odrive.find_any(timeout=10)
        axis = check_torque_ready(device, args.axis, args.iq)
        kt = float(axis.motor.config.torque_constant)
        print(f"Selected axis: {args.axis}; bus: {device.vbus_voltage:.2f} V")
        print(f"Nominal Iq: {args.direction * args.iq:.3g} A, pulse at most {PULSE_SECONDS}s")
        print(f"Internal torque command (not physical torque): {args.direction * args.iq * kt:.5g}")
        print(f"Early speed stop: {EARLY_SPEED_LIMIT} turn/s; phase limit: {PHASE_LIMIT} A")
        snapshot(device, temporary_settings(args.axis, kt))
        if not args.execute:
            print("DRY RUN. No settings changed and no state requested.")
            return 0
        if not sys.stdin.isatty():
            raise RuntimeError("Execution requires an interactive terminal.")
        print(LIPO6S.operator_checks)
        print("Confirm secured robot, free wheels, brake resistor, isolated command "
              "sources and hardware power cut-off. Keep clear of the wheel.")
        confirmation = f"TORQUE AXIS {args.axis}"
        if input(f"Type {confirmation} to proceed: ") != confirmation:
            print("Cancelled. No state requested.")
            return 1
        result = run_torque_validation(device, args.axis, args.direction, args.iq)
        print_result(result)
        if args.direction * result.motion.delta_count < 3:
            print("INCONCLUSIVE: insufficient movement. No automatic increase or retry.")
            return 2
        print("MOTION OBSERVED. Review direction and torque/current response.")
        print("No configuration saved.")
        return 0
    except KeyboardInterrupt:
        print("Interrupted. Verify state and safety.", file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Torque validation stopped: {error}", file=sys.stderr)
        if device is not None:
            report_idle_faults(device)
        print("Check axis state and hardware safety before any retry.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
