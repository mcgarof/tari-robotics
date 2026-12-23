from types import SimpleNamespace
import unittest
from unittest.mock import patch

from calibrate import (
    IDLE,
    MOTOR_CALIBRATION,
    ENCODER_OFFSET_CALIBRATION,
    check_errors,
    check_profile,
    read_result,
    run_motor_calibration,
    run_encoder_calibration,
    validate_hall_delta,
)
from configure import BENCH12V, configuration, get_property


class Axis:
    def __init__(self):
        self.current_state = IDLE
        self.error = 0
        self.config = SimpleNamespace(
            startup_closed_loop_control=False,
            startup_encoder_index_search=False,
            startup_encoder_offset_calibration=False,
            startup_homing=False,
            startup_motor_calibration=False,
            startup_sensorless_control=False,
            calibration_lockin=SimpleNamespace(),
        )
        self.motor = SimpleNamespace(
            error=0,
            is_calibrated=False,
            config=SimpleNamespace(pre_calibrated=False,
                                   phase_resistance=0.0, phase_inductance=0.0,
                                   direction=0),
        )
        self.encoder = SimpleNamespace(
            error=0, is_ready=False, calib_scan_response=0.0,
            config=SimpleNamespace(pre_calibrated=False, offset=0, offset_float=0.0)
        )
        self.controller = SimpleNamespace(error=0)
        self.requests = []

    @property
    def requested_state(self):
        return self.requests[-1] if self.requests else 0

    @requested_state.setter
    def requested_state(self, state):
        self.requests.append(state)
        if state == IDLE:
            self.current_state = IDLE


def simulated_device():
    device = SimpleNamespace(
        fw_version_major=0,
        fw_version_minor=5,
        fw_version_revision=1,
        vbus_voltage=22.93,
        config=SimpleNamespace(dc_max_negative_current=-1e-6),
        axis0=Axis(),
        axis1=Axis(),
    )
    for setting in configuration(0, 5.0):
        owner, name = get_property(device, setting.path)
        setattr(owner, name, setting.value)
    return device


class Clock:
    def __init__(self, callback):
        self.now = 0.0
        self.callback = callback

    def clock(self):
        return self.now

    def sleep(self, duration):
        self.now += duration
        self.callback(self.now)


class CalibrationTest(unittest.TestCase):
    def test_error_check_fails_fast_by_default(self):
        device = simulated_device()

        class UnreadableMotor:
            @property
            def error(self):
                raise AssertionError("Should stop after first fault")

        device.axis0.error = 0x200
        device.axis0.motor = UnreadableMotor()
        with self.assertRaisesRegex(RuntimeError, "Axis 0 axis error: 0x200"):
            check_errors(device)

    def test_check_profile_is_read_only(self):
        device = simulated_device()
        self.assertIs(check_profile(device, 0), device.axis0)
        self.assertEqual(device.axis0.requests, [])
        self.assertEqual(device.axis1.requests, [])

    def test_bench_profile_readback_prevents_wrong_supply_configuration(self):
        device = simulated_device()
        device.vbus_voltage = 12
        with self.assertRaisesRegex(ValueError, "DC limit"):
            check_profile(device, 0, BENCH12V)
        for setting in configuration(0, 1, BENCH12V):
            owner, name = get_property(device, setting.path)
            setattr(owner, name, setting.value)
        self.assertIs(check_profile(device, 0, BENCH12V), device.axis0)
        self.assertEqual(device.axis0.requests, [])
        with self.assertRaisesRegex(RuntimeError, "Bus voltage"):
            check_profile(device, 0)

    def test_bench_run_aborts_when_voltage_drops(self):
        device = simulated_device()
        device.vbus_voltage = 12
        for setting in configuration(0, 1, BENCH12V):
            owner, name = get_property(device, setting.path)
            setattr(owner, name, setting.value)
        clock = Clock(lambda _: setattr(device, "vbus_voltage", 9))
        with self.assertRaisesRegex(RuntimeError, "Bus voltage"):
            run_motor_calibration(
                device, 0, BENCH12V, clock=clock.clock, sleep=clock.sleep
            )
        self.assertEqual(device.axis0.requests, [MOTOR_CALIBRATION, IDLE])

    def test_profile_mismatch_prevents_request(self):
        device = simulated_device()
        device.axis0.motor.config.pole_pairs = 7
        with self.assertRaisesRegex(RuntimeError, "profile mismatch"):
            run_motor_calibration(device, 0)
        self.assertEqual(device.axis0.requests, [])

    def test_preexisting_calibration_rejected(self):
        device = simulated_device()
        device.axis0.motor.is_calibrated = True
        with self.assertRaisesRegex(RuntimeError, "already calibrated"):
            run_motor_calibration(device, 0)
        self.assertEqual(device.axis0.requests, [])

    def test_success_with_initial_idle_and_running_state(self):
        device = simulated_device()

        def update(now):
            if now >= 0.2:
                device.axis0.current_state = IDLE
                device.axis0.motor.is_calibrated = True
                device.axis0.motor.config.phase_resistance = 0.2
                device.axis0.motor.config.phase_inductance = 0.0002
            elif now >= 0.1:
                device.axis0.current_state = MOTOR_CALIBRATION

        clock = Clock(update)
        result = run_motor_calibration(
            device, 0, clock=clock.clock, sleep=clock.sleep
        )
        self.assertEqual(result.phase_resistance, 0.2)
        self.assertEqual(result.phase_inductance, 0.0002)
        self.assertEqual(device.axis0.requests, [MOTOR_CALIBRATION])
        self.assertEqual(device.axis1.requests, [])

    def test_fast_completion_between_polls(self):
        device = simulated_device()

        def update(_):
            device.axis0.motor.is_calibrated = True
            device.axis0.motor.config.phase_resistance = 0.2
            device.axis0.motor.config.phase_inductance = 0.0002

        clock = Clock(update)
        result = run_motor_calibration(
            device, 0, clock=clock.clock, sleep=clock.sleep
        )
        self.assertEqual(result.phase_inductance, 0.0002)

    def test_motor_error_requests_idle(self):
        device = simulated_device()

        def update(_):
            device.axis0.current_state = MOTOR_CALIBRATION
            device.axis0.motor.error = 4

        clock = Clock(update)
        with self.assertRaisesRegex(RuntimeError, "motor error"):
            run_motor_calibration(device, 0, clock=clock.clock, sleep=clock.sleep)
        self.assertEqual(device.axis0.requests, [MOTOR_CALIBRATION, IDLE])
        self.assertEqual(device.axis1.requests, [])

    def test_start_timeout_requests_idle(self):
        device = simulated_device()
        clock = Clock(lambda _: None)
        with self.assertRaisesRegex(RuntimeError, "did not start"):
            run_motor_calibration(device, 0, clock=clock.clock, sleep=clock.sleep)
        self.assertEqual(device.axis0.requests, [MOTOR_CALIBRATION, IDLE])

    def test_running_timeout_requests_idle(self):
        device = simulated_device()
        clock = Clock(lambda _: setattr(device.axis0, "current_state", MOTOR_CALIBRATION))
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            run_motor_calibration(device, 0, clock=clock.clock, sleep=clock.sleep)
        self.assertEqual(device.axis0.requests, [MOTOR_CALIBRATION, IDLE])

    def test_other_axis_no_longer_idle(self):
        device = simulated_device()
        clock = Clock(lambda _: setattr(device.axis1, "current_state", 8))
        with self.assertRaisesRegex(RuntimeError, "Unselected axis"):
            run_motor_calibration(device, 0, clock=clock.clock, sleep=clock.sleep)
        self.assertEqual(device.axis0.requests, [MOTOR_CALIBRATION, IDLE])

    def test_keyboard_interrupt_requests_idle(self):
        device = simulated_device()
        with self.assertRaises(KeyboardInterrupt):
            run_motor_calibration(
                device, 0, clock=lambda: 0.0, sleep=interrupt
            )
        self.assertEqual(device.axis0.requests, [MOTOR_CALIBRATION, IDLE])

    def test_stop_failure_reported(self):
        device = simulated_device()
        clock = Clock(lambda _: None)
        with patch("calibrate.request_idle", side_effect=RuntimeError("USB lost")):
            with self.assertRaisesRegex(RuntimeError, "STOP NOT VERIFIED"):
                run_motor_calibration(device, 0, clock=clock.clock, sleep=clock.sleep)

    def test_hall_count_tolerance(self):
        for delta in (88, 90, 92, -90):
            validate_hall_delta(delta, 90)
        for delta in (0, 61, 93, -60):
            with self.subTest(delta=delta), self.assertRaisesRegex(
                RuntimeError, "Effective Hall count mismatch"
            ):
                validate_hall_delta(delta, 90)

    def test_encoder_requires_motor_calibration_first(self):
        device = simulated_device()
        with self.assertRaisesRegex(RuntimeError, "motor calibration is required"):
            run_encoder_calibration(device, 0, hall_delta=90)
        self.assertEqual(device.axis0.requests, [])

    def test_encoder_rejects_wrong_effective_counts(self):
        device = calibrated_motor()
        with self.assertRaisesRegex(RuntimeError, "Effective Hall count mismatch"):
            run_encoder_calibration(device, 0, hall_delta=61)
        self.assertEqual(device.axis0.requests, [])

    def test_encoder_success_uses_encoder_completion_and_legacy_direction(self):
        device = calibrated_motor()

        def update(now):
            if now >= 0.2:
                device.axis0.current_state = IDLE
                device.axis0.encoder.is_ready = True
                device.axis0.encoder.config.offset = 23
                device.axis0.encoder.config.offset_float = 0.25
                device.axis0.encoder.calib_scan_response = 48.0
                device.axis0.motor.config.direction = -1
            elif now >= 0.1:
                device.axis0.current_state = ENCODER_OFFSET_CALIBRATION

        clock = Clock(update)
        result = run_encoder_calibration(
            device, 0, hall_delta=92, clock=clock.clock, sleep=clock.sleep
        )
        self.assertEqual(result.direction, -1)
        self.assertEqual(result.offset, 23)
        self.assertEqual(device.axis0.requests, [ENCODER_OFFSET_CALIBRATION])
        self.assertEqual(device.axis1.requests, [])

    def test_encoder_does_not_accept_motor_ready_as_success(self):
        device = calibrated_motor()
        clock = Clock(lambda _: None)
        with self.assertRaisesRegex(RuntimeError, "Encoder calibration did not start"):
            run_encoder_calibration(
                device, 0, hall_delta=90, clock=clock.clock, sleep=clock.sleep
            )
        self.assertEqual(device.axis0.requests, [ENCODER_OFFSET_CALIBRATION, IDLE])

    def test_encoder_error_requests_idle(self):
        device = calibrated_motor()

        def update(_):
            device.axis0.current_state = ENCODER_OFFSET_CALIBRATION
            device.axis0.encoder.error = 16

        clock = Clock(update)
        with self.assertRaisesRegex(RuntimeError, "encoder error"):
            run_encoder_calibration(
                device, 0, hall_delta=90, clock=clock.clock, sleep=clock.sleep
            )
        self.assertEqual(device.axis0.requests, [ENCODER_OFFSET_CALIBRATION, IDLE])

    def test_invalid_encoder_result_requests_idle(self):
        device = calibrated_motor()
        clock = Clock(lambda _: setattr(device.axis0.encoder, "is_ready", True))
        with self.assertRaisesRegex(RuntimeError, "invalid parameters"):
            run_encoder_calibration(
                device, 0, hall_delta=90, clock=clock.clock, sleep=clock.sleep
            )
        self.assertEqual(device.axis0.requests, [ENCODER_OFFSET_CALIBRATION, IDLE])

    def test_invalid_result(self):
        device = simulated_device()
        with self.assertRaisesRegex(RuntimeError, "invalid electrical"):
            read_result(device.axis0)


def calibrated_motor():
    device = simulated_device()
    device.axis0.motor.is_calibrated = True
    device.axis0.motor.config.phase_resistance = 0.267568
    device.axis0.motor.config.phase_inductance = 0.000396357
    return device


def interrupt(_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    unittest.main()
