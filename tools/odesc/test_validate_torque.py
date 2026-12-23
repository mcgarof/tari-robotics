from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_calibrate import Clock
from test_configure_feedback import feedback_device
from validate_motor import CLOSED_LOOP, IDLE, snapshot
from validate_torque import (
    EARLY_SPEED_LIMIT, IQ_RAMP_RATE, check_torque_ready, run_torque_validation,
    temporary_settings,
)


def torque_device():
    device = feedback_device()
    for axis in (device.axis0, device.axis1):
        axis.encoder.config.bandwidth = 100.0
        axis.motor.config.current_control_bandwidth = 100.0
        axis.controller.torque_setpoint = 0.0
        axis.controller.config.torque_ramp_rate = 0.01
        axis.controller.config.enable_current_mode_vel_limit = True
        axis.controller.config.anticogging = SimpleNamespace(anticogging_enabled=True)
    return device


def simulate(device, speed=0.15):
    axis = device.axis0

    def update(_):
        if axis.requested_state != CLOSED_LOOP:
            return
        axis.current_state = CLOSED_LOOP
        axis.controller.torque_setpoint = axis.controller.input_torque
        iq = axis.controller.input_torque / axis.motor.config.torque_constant
        axis.motor.current_control.Iq_setpoint = iq
        axis.motor.current_control.Iq_measured = iq
        axis.encoder.vel_estimate = speed if iq > 0 else -speed if iq < 0 else 0.0
        if iq:
            axis.encoder.shadow_count += 1 if iq > 0 else -1

    return update


class TorqueValidationTest(unittest.TestCase):
    def test_dry_run_is_read_only_and_preserves_protections(self):
        device = torque_device()
        axis = check_torque_ready(device, 0, 0.8)
        settings = temporary_settings(0, 0.04)
        values = {setting.path: setting.value for setting in settings}
        self.assertEqual(values["axis0.controller.config.control_mode"], 1)
        self.assertEqual(values["axis0.controller.config.input_mode"], 6)
        self.assertEqual(values["axis0.motor.config.current_lim"], 1.0)
        self.assertEqual(values["axis0.motor.config.torque_lim"], 0.04)
        self.assertTrue(values["axis0.controller.config.enable_overspeed_error"])
        self.assertTrue(values["axis0.controller.config.enable_current_mode_vel_limit"])
        self.assertAlmostEqual(values["axis0.controller.config.torque_ramp_rate"],
                               IQ_RAMP_RATE * 0.04)
        with patch("builtins.print"):
            snapshot(device, settings)
        self.assertEqual(axis.requests, [])
        self.assertEqual(axis.motor.config.current_lim, 5.0)

    def test_nominal_positive_pulse_and_restoration(self):
        device = torque_device()
        axis = device.axis0
        observed = []

        def update(now):
            self.assertEqual(axis.motor.config.current_lim, 1.0)
            self.assertEqual(axis.controller.config.control_mode, 1)
            self.assertTrue(axis.config.enable_watchdog)
            observed.append(axis.controller.input_torque)
            simulate(device)(now)

        clock = Clock(update)
        with patch("builtins.print"):
            result = run_torque_validation(
                device, 0, 1, 0.8, clock=clock.clock, sleep=clock.sleep,
            )
        self.assertGreater(result.motion.delta_count, 0)
        self.assertAlmostEqual(max(observed), 0.032)
        self.assertEqual(observed[0], 0.0)
        self.assertEqual({sample.phase for sample in result.samples},
                         {"entry", "pulse", "ramp_down"})
        self.assertEqual(axis.requests, [CLOSED_LOOP, IDLE])
        self.assertEqual(device.axis1.requests, [])
        self.assertEqual(axis.controller.config.control_mode, 3)
        self.assertEqual(axis.motor.config.current_lim, 5.0)
        self.assertEqual(axis.controller.input_torque, 0.0)
        self.assertFalse(axis.config.enable_watchdog)
        self.assertTrue(axis.controller.config.anticogging.anticogging_enabled)
        self.assertFalse(result.early_speed_stop)

    def test_early_speed_stop_skips_ramp_and_requests_idle(self):
        device = torque_device()
        clock = Clock(simulate(device, EARLY_SPEED_LIMIT + 0.01))
        with patch("builtins.print"):
            result = run_torque_validation(
                device, 0, 1, 0.8, clock=clock.clock, sleep=clock.sleep,
            )
        self.assertTrue(result.early_speed_stop)
        self.assertNotIn("ramp_down", {sample.phase for sample in result.samples})
        self.assertEqual(device.axis0.requests, [CLOSED_LOOP, IDLE])
        self.assertEqual(device.axis0.controller.input_torque, 0.0)

    def test_excess_speed_aborts_and_restores(self):
        device = torque_device()
        clock = Clock(simulate(device, 0.8))
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "exceeded limit"):
            run_torque_validation(
                device, 0, 1, 0.8, clock=clock.clock, sleep=clock.sleep,
            )
        self.assertEqual(device.axis0.requests, [CLOSED_LOOP, IDLE])
        self.assertFalse(device.axis0.config.enable_watchdog)

    def test_negative_pulse(self):
        device = torque_device()
        clock = Clock(simulate(device))
        with patch("builtins.print"):
            result = run_torque_validation(
                device, 0, -1, 0.6, clock=clock.clock, sleep=clock.sleep,
            )
        self.assertLess(result.motion.delta_count, 0)
        self.assertAlmostEqual(min(s.iq_setpoint for s in result.samples), -0.6)

    def test_rejects_unconsolidated_feedback_before_motion(self):
        device = torque_device()
        device.axis1.encoder.config.bandwidth = 1000.0
        with self.assertRaisesRegex(RuntimeError, "Feedback profile not consolidated"):
            run_torque_validation(device, 0, 1, 0.8)
        self.assertEqual(device.axis0.requests, [])

    def test_rejects_excess_nominal_current_before_motion(self):
        device = torque_device()
        with self.assertRaisesRegex(ValueError, "Unsupported nominal"):
            run_torque_validation(device, 0, 1, 1.2)
        self.assertEqual(device.axis0.requests, [])

    def test_unverified_idle_leaves_watchdog_enabled(self):
        device = torque_device()
        clock = Clock(simulate(device))
        with (
            patch("builtins.print"),
            patch("validate_motor.request_idle", side_effect=RuntimeError("USB lost")),
            self.assertRaisesRegex(RuntimeError, "STOP NOT VERIFIED"),
        ):
            run_torque_validation(device, 0, 1, 0.6, clock=clock.clock, sleep=clock.sleep)
        self.assertTrue(device.axis0.config.enable_watchdog)
        self.assertEqual(device.axis0.motor.config.current_lim, 1.0)


if __name__ == "__main__":
    unittest.main()
