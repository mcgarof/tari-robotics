# TARI ODESC commissioning tools

These Python utilities document the bench configuration used with the
ODESC 3.6 Dual and controller firmware **0.5.1**. The STM32 firmware and
debug protocol have [independent versions](../../docs/tari_debug_serial_protocol.md#firmware-identification-44b5b5).
The tools communicate directly with the drive over USB. They bypass the
STM32 safety state machine and Engineering Console command policy.

## Compatibility and preparation

- Use Python 3.10 or later on Linux or WSL with USB access to the intended
  device. The interactive Hall check requires a terminal.
- Hardware access requires the external [ODrive Python package](https://pypi.org/project/odrive/)
  and a compatible USB backend. The host package version is unpinned.
  Check the device's firmware and property layout before relying on any
  script. Compatibility with other boards or firmware revisions is unverified.
- Device discovery uses `odrive.find_any`. Expose only the intended controller.
  A preview can still connect and read the device.
- Review the [configuration profiles](configure.py) against the actual motor,
  Hall wiring, current sensing, supply and brake resistor. Some settings
  affect the whole board even when a single axis is selected.

## Scope of each utility

| Utility | Default and possible effects |
|---|---|
| [characterize_hall.py](characterize_hall.py) | Reads Hall transitions during manual rotation. Follow the phase isolation requirements in the script. |
| [configure.py](configure.py) | Previews the selected supply and axis settings. Explicit application writes configuration. |
| [calibrate.py](calibrate.py) | Inspects staged settings. Executing motor or encoder calibration can energize the motor and rotate the wheel. |
| [configure_feedback.py](configure_feedback.py) | Previews bandwidth changes for both calibrated axes using [feedback_profile.py](feedback_profile.py). Applying them writes both axes. |
| [validate_motor.py](validate_motor.py) | Previews an unloaded single-axis velocity check for the specified battery profile. Execution requests closed-loop operation. |
| [validate_torque.py](validate_torque.py) | Previews a single current-scaled torque pulse. Execution can cause motion. The pulse does not establish calibrated wheel torque. |

## Hardware limitations

Before powered work, assess the specific bench hazards. Secure the chassis
with wheels free to rotate, isolate other command sources and verify supply
protection, braking, wiring, cell monitoring where applicable, and an
accessible independent power disconnect. The scripts do not verify all
physical prerequisites. Software stop requests and temporary watchdog
settings cannot guarantee disarm or restoration of prior settings.

The [bring-up register](../../docs/tari_hardware_bringup.md) distinguishes
nominal observations from fault recovery. Dynamic trials remain blocked.
Keep measurement exports outside the source tree.

## Offline verification

From this directory, run the simulated-device unit tests without a drive.

```bash
python3 -m unittest discover -s . -p 'test_*.py'
```

These tests do not validate electrical protection or physical behavior.
