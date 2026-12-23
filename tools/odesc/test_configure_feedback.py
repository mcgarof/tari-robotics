import unittest
from unittest.mock import patch

from configure_feedback import check_feedback_ready, proposed_settings, stage_feedback
from test_validate_motor import ready_device


def feedback_device():
    device = ready_device()
    device.axis1 = ready_device().axis0
    for axis in (device.axis0, device.axis1):
        axis.motor.armed_state = 0
        axis.motor.config.requested_current_range = 25.0
        axis.motor.current_control.max_allowed_current = 30.375
        axis.motor.phase_current_rev_gain = 0.0125
    return device


class FeedbackProfileTest(unittest.TestCase):
    def test_only_four_bandwidth_settings(self):
        self.assertEqual({s.path for s in proposed_settings()}, {
            "axis0.motor.config.current_control_bandwidth",
            "axis0.encoder.config.bandwidth",
            "axis1.motor.config.current_control_bandwidth",
            "axis1.encoder.config.bandwidth",
        })
        self.assertTrue(all(s.value == 100.0 for s in proposed_settings()))

    def test_staging_preserves_calibration_limits_and_no_state_request(self):
        device = feedback_device()
        with patch("builtins.print"):
            stage_feedback(device)
        for axis in (device.axis0, device.axis1):
            self.assertEqual(axis.motor.config.current_control_bandwidth, 100.0)
            self.assertEqual(axis.encoder.config.bandwidth, 100.0)
            self.assertEqual(axis.motor.config.current_lim, 5.0)
            self.assertEqual(axis.motor.config.requested_current_range, 25.0)
            self.assertTrue(axis.motor.config.pre_calibrated)
            self.assertTrue(axis.encoder.config.pre_calibrated)
            self.assertEqual(axis.controller.config.control_mode, 3)
            self.assertFalse(axis.config.enable_watchdog)
            self.assertEqual(axis.requests, [])

    def test_rejects_inconsistent_sensing_before_writes(self):
        device = feedback_device()
        device.axis1.motor.current_control.max_allowed_current = 60.75
        with self.assertRaisesRegex(RuntimeError, "verified 25 A"):
            stage_feedback(device)
        self.assertEqual(device.axis0.encoder.config.bandwidth, 1000.0)

    def test_rejects_armed_axis(self):
        device = feedback_device()
        device.axis1.motor.armed_state = 1
        with self.assertRaisesRegex(RuntimeError, "not disarmed"):
            check_feedback_ready(device)

    def test_rejects_missing_saved_calibration(self):
        device = feedback_device()
        device.axis1.encoder.config.pre_calibrated = False
        with self.assertRaisesRegex(RuntimeError, "Saved motor and encoder calibration"):
            check_feedback_ready(device)


if __name__ == "__main__":
    unittest.main()
