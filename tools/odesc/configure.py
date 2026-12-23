#!/usr/bin/env python3
"""Stage the TARI ODESC 0.5.1 single-axis commissioning configuration.

Dry run by default. No motor-state requests, no reboot and no configuration
save. The operator must independently verify the selected power source, wiring,
hardware protection, brake resistor and isolation before applying configuration.
"""

import argparse
from dataclasses import dataclass
import math
import sys


FIRMWARE = (0, 5, 1)
IDLE = 1
CALIBRATION_CURRENT = 3.0
PHASE_CURRENT_LIMIT = 5.0
STARTUP_FLAGS = (
    "startup_closed_loop_control",
    "startup_encoder_index_search",
    "startup_encoder_offset_calibration",
    "startup_homing",
    "startup_motor_calibration",
    "startup_sensorless_control",
)


@dataclass(frozen=True)
class PowerProfile:
    name: str
    bus_min: float
    bus_max: float
    max_dc_current: float
    operator_checks: str


LIPO6S = PowerProfile(
    "lipo6s", 21.0, 25.0, 5.0,
    "Verify cell voltages, suitable DC fuse, and battery isolation.",
)
BENCH12V = PowerProfile(
    "bench12v", 10.0, 13.0, 1.0,
    "Verify a 12 V current-limited DC source, supply output limit at most "
    "1 A, suitable wiring/protection, and no battery connected.",
)
POWER_PROFILES = {profile.name: profile for profile in (LIPO6S, BENCH12V)}


@dataclass(frozen=True)
class Setting:
    path: str
    value: float | int | bool


def configuration(
    axis: int, dc_limit: float, profile: PowerProfile = LIPO6S,
) -> tuple[Setting, ...]:
    """Describe a commissioning profile, not a final operating configuration."""
    if axis not in (0, 1):
        raise ValueError("Axis must be 0 or 1.")
    if not math.isfinite(dc_limit) or not 0 < dc_limit <= profile.max_dc_current:
        raise ValueError(
            f"{profile.name}: DC limit must be positive and at most "
            f"{profile.max_dc_current} A."
        )

    prefix = f"axis{axis}"
    motor = f"{prefix}.motor.config"
    encoder = f"{prefix}.encoder.config"
    return (
        Setting("config.dc_bus_undervoltage_trip_level", profile.bus_min),
        Setting("config.dc_bus_overvoltage_trip_level", profile.bus_max),
        Setting("config.dc_max_positive_current", dc_limit),
        Setting("config.brake_resistance", 2.0),
        Setting("config.max_regen_current", 0.0),
        Setting("config.enable_dc_bus_overvoltage_ramp", False),
        Setting(f"{motor}.motor_type", 0),
        Setting(f"{motor}.pole_pairs", 15),
        Setting(f"{motor}.calibration_current", CALIBRATION_CURRENT),
        Setting(f"{motor}.resistance_calib_max_voltage", 2.0),
        Setting(f"{motor}.current_lim", PHASE_CURRENT_LIMIT),
        Setting(f"{prefix}.config.calibration_lockin.current", CALIBRATION_CURRENT),
        Setting(f"{encoder}.cpr", 90),
        Setting(f"{encoder}.use_index", False),
        Setting(f"{encoder}.ignore_illegal_hall_state", False),
        Setting(f"{encoder}.mode", 1),
    )


def get_property(device, path: str):
    parts = path.split(".")
    owner = device
    for part in parts[:-1]:
        owner = getattr(owner, part)
    return owner, parts[-1]


def equal(actual, expected) -> bool:
    if isinstance(expected, float):
        return math.isclose(actual, expected, rel_tol=1e-6, abs_tol=1e-8)
    return actual == expected


def require_idle(device) -> None:
    for index, axis in enumerate((device.axis0, device.axis1)):
        if axis.current_state != IDLE:
            raise RuntimeError(f"Axis {index} is not IDLE.")


def preflight(
    device, index: int, profile: PowerProfile = LIPO6S, *,
    require_uncalibrated: bool = True,
) -> None:
    firmware = (
        device.fw_version_major,
        device.fw_version_minor,
        device.fw_version_revision,
    )
    if firmware != FIRMWARE:
        raise RuntimeError(f"Expected firmware {FIRMWARE}, found {firmware}.")
    require_idle(device)
    if not profile.bus_min < device.vbus_voltage < profile.bus_max:
        raise RuntimeError(
            f"Bus voltage outside the {profile.name} "
            f"{profile.bus_min}-{profile.bus_max} V commissioning window."
        )
    for axis_index, axis in enumerate((device.axis0, device.axis1)):
        for flag in STARTUP_FLAGS:
            if getattr(axis.config, flag):
                raise RuntimeError(f"Axis {axis_index}: {flag} is enabled.")
    axis = (device.axis0, device.axis1)[index]
    if require_uncalibrated and (
        axis.motor.config.pre_calibrated or axis.encoder.config.pre_calibrated
    ):
        raise RuntimeError("Refusing to change a previously calibrated axis.")
    negative_limit = device.config.dc_max_negative_current
    if not math.isfinite(negative_limit) or not -0.01 <= negative_limit <= 0:
        raise RuntimeError("Unexpected regeneration trip limit; review before proceeding.")


def preview(device, settings: tuple[Setting, ...]) -> list[Setting]:
    """Read all values before permitting writes; return only required changes."""
    changes = []
    for setting in settings:
        owner, name = get_property(device, setting.path)
        actual = getattr(owner, name)
        changed = not equal(actual, setting.value)
        print(f"{setting.path}: {actual} -> {setting.value}"
              + ("" if changed else " (unchanged)"))
        if changed:
            changes.append(setting)
    return changes


def apply_changes(device, changes: list[Setting]) -> None:
    """Write and verify one setting at a time; stop on the first failure."""
    for setting in changes:
        require_idle(device)
        owner, name = get_property(device, setting.path)
        setattr(owner, name, setting.value)
        actual = getattr(owner, name)
        if not equal(actual, setting.value):
            raise RuntimeError(
                f"Readback mismatch for {setting.path}: expected "
                f"{setting.value}, got {actual}."
            )
        print(f"Verified: {setting.path} = {actual}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--axis", type=int, choices=(0, 1), required=True)
    parser.add_argument("--profile", choices=POWER_PROFILES, default=LIPO6S.name,
                        help="Power source profile (default: lipo6s)")
    parser.add_argument("--dc-current-limit", type=float, required=True,
                        help="Explicit DC limit within the selected profile maximum")
    parser.add_argument("--apply", action="store_true",
                        help="Write the displayed changes after confirmation")
    args = parser.parse_args()

    try:
        profile = POWER_PROFILES[args.profile]
        settings = configuration(args.axis, args.dc_current_limit, profile)
        import odrive

        device = odrive.find_any(timeout=10)
        preflight(device, args.axis, profile)
        print(f"Power profile: {profile.name}")
        print(f"Bus voltage: {device.vbus_voltage:.2f} V")
        print(f"Regeneration trip limit (unchanged): "
              f"{device.config.dc_max_negative_current} A")
        print("\nProposed commissioning settings (global power + selected axis):")
        changes = preview(device, settings)
        mode_changed = any(setting.path.endswith(".encoder.config.mode")
                           for setting in changes)
        if mode_changed:
            print("Encoder mode change requires an explicit save/reboot and "
                  "effective Hall count verification before encoder calibration.")

        if not args.apply:
            print("\nDRY RUN. No settings written.")
            return 0
        if not sys.stdin.isatty():
            raise RuntimeError("Apply requires an interactive terminal.")
        if not changes:
            print("\nNo changes required. No configuration saved.")
            return 0

        print(f"\n{profile.operator_checks}")
        print("Confirm brake resistor, immobilization, isolation and power cut-off.")
        print("Motor states will not be requested; settings will not be saved.")
        if input("Type APPLY to write these settings: ") != "APPLY":
            print("Cancelled. No settings written.")
            return 1

        preflight(device, args.axis, profile)
        apply_changes(device, changes)
        print("\nReadback verified. Nothing saved; no motor motion requested.")
        if mode_changed:
            print("Do not start calibration until configuration has been reviewed, "
                  "saved, rebooted and effective Hall count verified.")
        else:
            print("Verify effective settings before calibration; do not enable closed loop.")
        return 0
    except KeyboardInterrupt:
        print("\nInterrupted. Inspect current settings; no save attempted.",
              file=sys.stderr)
        return 130
    except Exception as error:
        print(f"Stopped: {error}", file=sys.stderr)
        print("If apply had started, RAM settings may be partially changed; "
              "inspect them before proceeding. No save attempted.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
