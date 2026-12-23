from types import SimpleNamespace
import unittest
from unittest.mock import patch

from configure import (
    BENCH12V,
    STARTUP_FLAGS,
    Setting,
    apply_changes,
    configuration,
    preflight,
    preview,
)


def simulated_device():
    def axis():
        return SimpleNamespace(
            current_state=1,
            config=SimpleNamespace(**{flag: False for flag in STARTUP_FLAGS}),
            motor=SimpleNamespace(config=SimpleNamespace(pre_calibrated=False)),
            encoder=SimpleNamespace(config=SimpleNamespace(pre_calibrated=False)),
        )

    return SimpleNamespace(
        fw_version_major=0,
        fw_version_minor=5,
        fw_version_revision=1,
        vbus_voltage=22.96,
        config=SimpleNamespace(dc_max_negative_current=-1e-6, brake_resistance=2.0),
        axis0=axis(),
        axis1=axis(),
    )


class ConfigurationTest(unittest.TestCase):
    def test_axis_specific_hall_profile(self):
        values = {setting.path: setting.value for setting in configuration(1, 5)}
        self.assertEqual(values["axis1.motor.config.pole_pairs"], 15)
        self.assertEqual(values["axis1.encoder.config.cpr"], 90)
        self.assertEqual(values["axis1.encoder.config.mode"], 1)
        self.assertEqual(values["axis1.motor.config.calibration_current"], 3)
        self.assertFalse(any(key.startswith("axis0.") for key in values))
        self.assertNotIn("config.dc_max_negative_current", values)

    def test_dc_limit_must_be_conservative(self):
        for limit in (-1, 0, 6, float("inf"), float("nan")):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                configuration(0, limit)

    def test_bench_profile_has_independent_limits(self):
        values = {setting.path: setting.value for setting in configuration(0, 1, BENCH12V)}
        self.assertEqual(values["config.dc_bus_undervoltage_trip_level"], 10)
        self.assertEqual(values["config.dc_bus_overvoltage_trip_level"], 13)
        self.assertEqual(values["config.dc_max_positive_current"], 1)
        self.assertEqual(values["config.max_regen_current"], 0)
        self.assertEqual(values["axis0.motor.config.calibration_current"], 3)
        with self.assertRaises(ValueError):
            configuration(0, 5, BENCH12V)

    def test_preflight_requires_correct_power_source_voltage(self):
        device = simulated_device()
        with self.assertRaisesRegex(RuntimeError, "Bus voltage"):
            preflight(device, 0, BENCH12V)
        device.vbus_voltage = 12
        preflight(device, 0, BENCH12V)
        with self.assertRaisesRegex(RuntimeError, "Bus voltage"):
            preflight(device, 0)

    def test_preflight_accepts_known_profile(self):
        preflight(simulated_device(), 0)

    def test_preflight_rejects_unexpected_firmware(self):
        device = simulated_device()
        device.fw_version_revision = 2
        with self.assertRaisesRegex(RuntimeError, "Expected firmware"):
            preflight(device, 0)

    def test_preflight_rejects_non_idle_other_axis(self):
        device = simulated_device()
        device.axis1.current_state = 8
        with self.assertRaisesRegex(RuntimeError, "not IDLE"):
            preflight(device, 0)

    def test_preflight_rejects_startup_motion(self):
        device = simulated_device()
        device.axis1.config.startup_closed_loop_control = True
        with self.assertRaisesRegex(RuntimeError, "startup_closed_loop_control"):
            preflight(device, 0)

    def test_preflight_rejects_outside_test_voltage(self):
        device = simulated_device()
        device.vbus_voltage = 20
        with self.assertRaisesRegex(RuntimeError, "Bus voltage"):
            preflight(device, 0)

    def test_preflight_rejects_precalibrated_axis(self):
        device = simulated_device()
        device.axis0.motor.config.pre_calibrated = True
        with self.assertRaisesRegex(RuntimeError, "previously calibrated"):
            preflight(device, 0)

    def test_preflight_rejects_relaxed_regen_limit(self):
        device = simulated_device()
        device.config.dc_max_negative_current = -1
        with self.assertRaisesRegex(RuntimeError, "regeneration"):
            preflight(device, 0)

    def test_preview_does_not_write(self):
        device = simulated_device()
        with patch("builtins.print"):
            changes = preview(device, (Setting("config.brake_resistance", 1.9),))
        self.assertEqual(len(changes), 1)
        self.assertEqual(device.config.brake_resistance, 2)

    def test_apply_only_requested_setting(self):
        device = simulated_device()
        with patch("builtins.print"):
            apply_changes(device, [Setting("config.brake_resistance", 2.1)])
        self.assertEqual(device.config.brake_resistance, 2.1)
        self.assertEqual(device.axis0.current_state, 1)
        self.assertEqual(device.axis1.current_state, 1)


if __name__ == "__main__":
    unittest.main()
