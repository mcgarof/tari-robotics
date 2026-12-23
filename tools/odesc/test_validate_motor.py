from types import SimpleNamespace
import unittest
import io
from contextlib import redirect_stdout
from unittest.mock import patch

from configure import configuration, get_property
from test_calibrate import Clock, simulated_device
from validate_motor import (
    CLOSED_LOOP, IDLE, check_ready, print_trace, report_idle_faults, run_validation, snapshot,
    temporary_settings,
)


def ready_device():
    device = simulated_device()
    for setting in configuration(0, 2.0):
        owner, name = get_property(device, setting.path)
        setattr(owner, name, setting.value)
    axis = device.axis0
    axis.motor.config.pre_calibrated = True
    axis.encoder.config.pre_calibrated = True
    axis.encoder.config.bandwidth = 1000.0
    axis.motor.is_calibrated = True
    axis.encoder.is_ready = True
    axis.motor.config.direction = 1
    axis.motor.config.phase_resistance = 0.269
    axis.motor.config.phase_inductance = 0.000364
    axis.motor.config.torque_constant = 0.04
    axis.motor.config.current_lim_margin = 8.0
    axis.motor.config.current_control_bandwidth = 1000.0
    axis.motor.config.requested_current_range = 60.0
    axis.motor.phase_current_rev_gain = 0.025
    axis.motor.config.torque_lim = float("inf")
    axis.motor.current_control = SimpleNamespace(Iq_measured=0.0, Id_measured=0.0, Iq_setpoint=0.0,
                                                        max_allowed_current=60.75)
    axis.encoder.vel_estimate = 0.0
    axis.encoder.shadow_count = 0
    axis.config.watchdog_timeout = 0.0
    axis.config.enable_watchdog = False
    axis.feeds = 0

    def feed():
        axis.feeds += 1

    axis.watchdog_feed = feed
    axis.controller.input_vel = 0.0
    axis.controller.vel_setpoint = 0.0
    axis.controller.input_torque = 0.0
    axis.controller.config = SimpleNamespace(
        control_mode=3, input_mode=1, vel_ramp_rate=1.0, vel_gain=0.1667,
        vel_integrator_gain=0.3333, enable_vel_limit=True, vel_limit=2.0,
        enable_overspeed_error=True, vel_limit_tolerance=1.2,
    )
    return device


def follow_command(device):
    axis = device.axis0
    if axis.requested_state == CLOSED_LOOP:
        axis.current_state = CLOSED_LOOP
        axis.encoder.vel_estimate = axis.controller.input_vel
        axis.controller.vel_setpoint = axis.controller.input_vel
        axis.motor.current_control.Iq_setpoint = 0.4 if axis.controller.input_vel else 0.0
        axis.motor.current_control.Iq_measured = 0.5 if axis.controller.input_vel else 0.0
        if axis.controller.input_vel:
            axis.encoder.shadow_count += 1 if axis.controller.input_vel > 0 else -1


class ValidationTest(unittest.TestCase):
    def test_dry_run_snapshot_is_read_only(self):
        device = ready_device()
        axis = check_ready(device, 0)
        with patch("builtins.print"):
            snapshot(device, temporary_settings(0, axis.motor.config.torque_constant))
        self.assertEqual(axis.requests, [])
        self.assertEqual(axis.motor.config.current_lim, 5.0)
        self.assertEqual(axis.encoder.config.bandwidth, 1000.0)
        self.assertEqual(axis.motor.config.current_control_bandwidth, 1000.0)
        self.assertFalse(axis.config.enable_watchdog)

    def test_requires_saved_calibration(self):
        device = ready_device()
        device.axis0.encoder.config.pre_calibrated = False
        with self.assertRaisesRegex(RuntimeError, "Saved motor and encoder"):
            check_ready(device, 0)

    def test_rejects_excess_dc_limit(self):
        device = ready_device()
        device.config.dc_max_positive_current = 5
        with self.assertRaisesRegex(RuntimeError, "DC current limit"):
            check_ready(device, 0)

    def test_rejects_unavailable_watchdog(self):
        device = ready_device()
        device.axis0.watchdog_feed = None
        with self.assertRaisesRegex(RuntimeError, "watchdog feed"):
            check_ready(device, 0)

    def test_success_restores_limits_and_watchdog(self):
        device = ready_device()
        axis = device.axis0
        def update(_):
            self.assertEqual(axis.encoder.config.bandwidth, 100.0)
            self.assertEqual(axis.motor.config.current_control_bandwidth, 100.0)
            self.assertEqual(axis.motor.config.current_lim, 1.0)
            self.assertTrue(axis.controller.config.enable_overspeed_error)
            self.assertEqual(axis.controller.config.vel_limit, 0.5)
            follow_command(device)

        fake = Clock(update)
        with patch("builtins.print"):
            result = run_validation(
                device, 0, 1, clock=fake.clock, sleep=fake.sleep
            )
        self.assertGreater(result.delta_count, 0)
        self.assertIsNone(result.trace)
        self.assertEqual(axis.requests, [CLOSED_LOOP, IDLE])
        self.assertEqual(device.axis1.requests, [])
        self.assertGreater(axis.feeds, 10)
        self.assertFalse(axis.config.enable_watchdog)
        self.assertEqual(axis.motor.config.current_lim, 5.0)
        self.assertEqual(axis.encoder.config.bandwidth, 1000.0)
        self.assertEqual(axis.motor.config.current_control_bandwidth, 1000.0)
        self.assertEqual(axis.motor.config.current_lim_margin, 8.0)
        self.assertEqual(axis.motor.config.torque_lim, float("inf"))
        self.assertEqual(axis.controller.config.control_mode, 3)
        self.assertEqual(axis.controller.input_vel, 0)
        self.assertEqual(axis.controller.input_torque, 0)

    def test_trace_distinguishes_signed_current_components(self):
        device = ready_device()

        def update(_):
            follow_command(device)
            device.axis0.motor.current_control.Id_measured = -0.15

        fake = Clock(update)
        with patch("builtins.print"):
            result = run_validation(
                device, 0, 1, clock=fake.clock, sleep=fake.sleep, trace=True,
            )
        self.assertEqual(device.axis0.current_state, IDLE)
        samples = result.trace
        self.assertIsNotNone(samples)
        self.assertLessEqual(len(samples), 160)
        self.assertEqual({s.phase for s in samples}, {"entry", "run", "settle"})
        self.assertTrue(any(s.iq_setpoint == 0.4 and s.iq_measured == 0.5
                            and s.id_measured == -0.15 for s in samples))
        with redirect_stdout(io.StringIO()) as output:
            print_trace(result)
        self.assertIn("iq_setpoint_a,iq_measured_a,id_measured_a", output.getvalue())

    def test_missing_trace_api_aborts_before_writes(self):
        device = ready_device()
        del device.axis0.motor.current_control.Iq_setpoint
        with self.assertRaises(AttributeError):
            run_validation(device, 0, 1, trace=True)
        self.assertEqual(device.axis0.requests, [])
        self.assertEqual(device.axis0.encoder.config.bandwidth, 1000.0)
        self.assertEqual(device.axis0.motor.config.current_control_bandwidth, 1000.0)

    def test_higher_stationary_iq_requires_characterized_sensing_range(self):
        device = ready_device()
        with self.assertRaisesRegex(RuntimeError, "verified 25 A sensing range"):
            run_validation(device, 0, 1, stationary_iq=0.8)
        self.assertEqual(device.axis0.requests, [])
        self.assertEqual(device.axis0.motor.config.current_lim, 5.0)

    def test_explicit_higher_stationary_iq_changes_only_velocity_gain(self):
        device = ready_device()
        axis = device.axis0
        axis.motor.config.requested_current_range = 25.0
        axis.motor.current_control.max_allowed_current = 30.375
        axis.motor.phase_current_rev_gain = 0.0125
        default = {s.path: s.value for s in temporary_settings(0, 0.04)}
        higher = {s.path: s.value for s in temporary_settings(0, 0.04, 0.8)}
        self.assertEqual(
            {path for path in default if default[path] != higher[path]},
            {"axis0.controller.config.vel_gain"},
        )

        def update(_):
            self.assertAlmostEqual(axis.controller.config.vel_gain, 0.16)
            self.assertEqual(axis.motor.config.current_lim, 1.0)
            self.assertEqual(axis.motor.config.torque_lim, 0.04)
            self.assertTrue(axis.controller.config.enable_overspeed_error)
            follow_command(device)

        fake = Clock(update)
        with patch("builtins.print"):
            run_validation(
                device, 0, 1, stationary_iq=0.8, clock=fake.clock, sleep=fake.sleep,
            )
        self.assertEqual(axis.controller.config.vel_gain, 0.1667)
        self.assertEqual(axis.motor.config.current_lim, 5.0)
        self.assertEqual(axis.motor.config.requested_current_range, 25.0)

    def test_out_of_range_stationary_iq_rejected(self):
        device = ready_device()
        with self.assertRaisesRegex(ValueError, "Unsupported nominal"):
            run_validation(device, 0, 1, stationary_iq=1.1)
        self.assertEqual(device.axis0.requests, [])

    def test_reverse_direction(self):
        device = ready_device()
        fake = Clock(lambda _: follow_command(device))
        with patch("builtins.print"):
            result = run_validation(
                device, 0, -1, clock=fake.clock, sleep=fake.sleep
            )
        self.assertLess(result.delta_count, 0)

    def test_excess_speed_aborts_and_restores(self):
        device = ready_device()

        def update(_):
            follow_command(device)
            device.axis0.encoder.vel_estimate = 0.8

        fake = Clock(update)
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "exceeded limit"):
            run_validation(device, 0, 1, clock=fake.clock, sleep=fake.sleep)
        self.assertEqual(device.axis0.requests, [CLOSED_LOOP, IDLE])
        self.assertFalse(device.axis0.config.enable_watchdog)
        self.assertEqual(device.axis0.encoder.config.bandwidth, 1000.0)
        self.assertEqual(device.axis0.motor.config.current_control_bandwidth, 1000.0)

    def test_entry_timeout_requests_idle(self):
        device = ready_device()
        fake = Clock(lambda _: None)
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "entry timed out"):
            run_validation(device, 0, 1, clock=fake.clock, sleep=fake.sleep)
        self.assertEqual(device.axis0.requests, [CLOSED_LOOP, IDLE])

    def test_stop_failure_does_not_restore_watchdog(self):
        device = ready_device()
        fake = Clock(lambda _: follow_command(device))
        with (
            patch("builtins.print"),
            patch("validate_motor.request_idle", side_effect=RuntimeError("USB lost")),
            self.assertRaisesRegex(RuntimeError, "STOP NOT VERIFIED"),
        ):
            run_validation(device, 0, 1, clock=fake.clock, sleep=fake.sleep)
        self.assertTrue(device.axis0.config.enable_watchdog)
        self.assertEqual(device.axis0.encoder.config.bandwidth, 100.0)
        self.assertEqual(device.axis0.motor.config.current_control_bandwidth, 100.0)

    def test_idle_fault_report_includes_monitored_subsystems(self):
        device = ready_device()
        device.axis0.error = 0x200
        device.axis0.motor.error = 0x10
        device.axis0.controller.error = 0x1
        with patch("builtins.print") as printer:
            report_idle_faults(device)
        message = printer.call_args.args[0]
        self.assertIn("Axis 0 axis error: 0x200", message)
        self.assertIn("Axis 0 motor error: 0x10", message)
        self.assertIn("Axis 0 controller error: 0x1", message)

    def test_no_full_fault_report_when_axis_not_idle(self):
        device = ready_device()
        device.axis0.current_state = CLOSED_LOOP
        with (
            patch("builtins.print") as printer,
            patch("validate_motor.check_errors") as check,
        ):
            report_idle_faults(device)
        check.assert_not_called()
        self.assertIn("diagnostics unavailable", printer.call_args.args[0])

    def test_failed_zero_write_still_requests_idle(self):
        device = ready_device()
        axis = device.axis0

        class Controller:
            def __init__(self, old):
                self.config = old.config
                self.error = 0
                self._velocity = 0.0
                self.vel_setpoint = 0.0
                self.input_torque = 0.0

            @property
            def input_vel(self):
                return self._velocity

            @input_vel.setter
            def input_vel(self, value):
                if self._velocity != 0 and value == 0:
                    raise RuntimeError("zero write failed")
                self._velocity = value

        axis.controller = Controller(axis.controller)
        fake = Clock(lambda _: follow_command(device))
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "zero setpoint"):
            run_validation(device, 0, 1, clock=fake.clock, sleep=fake.sleep)
        self.assertEqual(axis.requests, [CLOSED_LOOP, IDLE])
        self.assertFalse(axis.config.enable_watchdog)


if __name__ == "__main__":
    unittest.main()
