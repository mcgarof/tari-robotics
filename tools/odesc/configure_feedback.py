#!/usr/bin/env python3
"""Stage the validated bandwidth settings on both calibrated ODESC axes.

Dry run by default. Verifies the existing 25 A sensing range but does not
change it. Only the current controller and Hall estimator bandwidths are
written on explicit confirmation. No motor-state requests, save, or reboot.
"""

import argparse
import sys

from calibrate import check_saved_calibration
from configure import LIPO6S, apply_changes, preview, require_idle
from feedback_profile import feedback_settings, require_characterized_current_sensing


def check_feedback_ready(device) -> None:
    require_idle(device)
    if not 0 < device.config.dc_max_positive_current <= 2.0:
        raise RuntimeError("Retain the commissioning DC limit of at most 2 A.")
    for index in (0, 1):
        axis = check_saved_calibration(device, index, LIPO6S)
        if axis.motor.armed_state != 0:
            raise RuntimeError(f"Axis {index} is not disarmed.")
        if axis.config.enable_watchdog:
            raise RuntimeError(f"Axis {index} has unexpected active watchdog.")
        require_characterized_current_sensing(axis)


def proposed_settings():
    return (*feedback_settings(0), *feedback_settings(1))


def stage_feedback(device) -> None:
    # Re-read the complete profile after operator confirmation.
    check_feedback_ready(device)
    apply_changes(device, preview(device, proposed_settings()))
    check_feedback_ready(device)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true",
                        help="Stage the profile in RAM after manual confirmation")
    args = parser.parse_args()
    try:
        import odrive

        device = odrive.find_any(timeout=10)
        check_feedback_ready(device)
        print(f"Bus voltage: {device.vbus_voltage:.2f} V")
        print("Both axes: saved calibration, IDLE/disarmed, effective 25 A sensing verified.")
        changes = preview(device, proposed_settings())
        if not args.apply:
            print("DRY RUN. No settings written.")
            return 0
        if not changes:
            print("No changes required. No configuration saved.")
            return 0
        if not sys.stdin.isatty():
            raise RuntimeError("Apply requires an interactive terminal.")
        print(LIPO6S.operator_checks)
        print("Confirm configuration backup, isolated command sources, hardware protection "
              "and power cut-off. No state requests or automatic save.")
        if input("Type APPLY FEEDBACK to stage both axes: ") != "APPLY FEEDBACK":
            print("Cancelled. No settings written.")
            return 1
        stage_feedback(device)
        print("Readback verified. No motion requested and no configuration saved.")
        print("Review full configuration before saving and rebooting separately.")
        return 0
    except (Exception, KeyboardInterrupt) as error:
        print(f"Stopped: {error}", file=sys.stderr)
        print("Inspect RAM settings before any save; changes may be partial.",
              file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
