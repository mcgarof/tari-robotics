"""Opt-in capture start, bounded synthetic recording and API admission."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tari_engineering.models.motion_test import MotionStepRequest
from tari_engineering.protocol.motion_test import build_start_motion_test_command
from tari_engineering.session_api import create_app
from tari_engineering.transport.errors import TransportTimeoutError
from tari_engineering.transport.flight_demo import flight_demo_metadata
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse
from tari_engineering.transport.tuning_demo import TuningDemoDevice

_SESSION = "/api/v1/session"
_MOTION = f"{_SESSION}/motion-test"
_FLIGHT = f"{_SESSION}/flight-recorder"
_CONFIG = {
    "profile": "STEP",
    "velocity": 0.1,
    "steering": -0.02,
    "baseline_ms": 200,
    "excitation_ms": 500,
    "recovery_ms": 300,
}
_CAPTURE = {
    "session_id": 1,
    "config": _CONFIG,
    "capture": True,
    "confirm_discard": True,
}
_START = build_start_motion_test_command(MotionStepRequest.model_validate(_CONFIG))


class _ManualClock:
    def __init__(self) -> None:
        self.now_ns = 1_000_000_000

    def __call__(self) -> int:
        return self.now_ns

    def advance(self, ms: int) -> None:
        self.now_ns += ms * 1_000_000


class MotionCaptureStartApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = _ManualClock()
        self.device = TuningDemoDevice(clock_ns=self.clock)

        def factory() -> ReplayTransport:
            self.transport = self.device.create_transport()
            return self.transport

        self.client = self.enterContext(TestClient(create_app(factory)))
        self.assertEqual(self.client.post(f"{_SESSION}/connect").json()["state"], "READY")

    def status(self, session_id: int = 1) -> dict:
        response = self.client.post(f"{_FLIGHT}/status", json={"session_id": session_id})
        self.assertEqual(response.status_code, 200)
        return response.json()["status"]

    def start_capture(self, **overrides: object) -> None:
        response = self.client.post(f"{_MOTION}/start", json={**_CAPTURE, **overrides})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["outcome"], "ACKNOWLEDGED")

    def read(self, recorder: str, session_id: int = 1) -> dict:
        response = self.client.post(
            f"{_FLIGHT}/read", json={"session_id": session_id, "recorder": recorder}
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_confirmation_is_strict_and_invalid_bodies_never_reach_transport(self) -> None:
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            for body in (
                {**_CAPTURE, "confirm_discard": False},
                {**_CAPTURE, "capture": False},
                {**_CAPTURE, "capture": 1},
                {**_CAPTURE, "confirm_discard": "true"},
                {key: value for key, value in _CAPTURE.items() if key != "confirm_discard"},
            ):
                with self.subTest(body=body):
                    self.assertEqual(
                        self.client.post(f"{_MOTION}/start", json=body).status_code, 422
                    )
            execute.assert_not_awaited()

    def test_capture_starts_with_one_combined_wire_command_and_freezes_both_buffers(self) -> None:
        initial = self.status()
        self.assertTrue(initial["fast"]["frozen"])
        self.assertEqual(initial["fast"]["sample_count"], 3200)
        self.assertFalse(initial["capture"]["associated"])

        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            self.start_capture()
            self.assertEqual(
                [call.args[0] for call in execute.await_args_list],
                ["GET_FLIGHT_STATUS", "GET_MOTION_TEST_STATUS", _START + " capture=1"],
            )

        self.clock.advance(300)
        active = self.status()
        self.assertTrue(active["capture"]["active"])
        self.assertFalse(active["capture"]["associated"])
        self.assertFalse(active["fast"]["frozen"])
        self.assertEqual(active["fast"]["sample_count"], 301)
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            response = self.client.post(f"{_MOTION}/start", json=_CAPTURE)
            self.assertEqual(response.status_code, 409)
            execute.assert_awaited_once_with("GET_FLIGHT_STATUS", timeout_s=3.0)
        for endpoint, body in (
            ("rearm", {"session_id": 1, "confirm_discard": True}),
            ("snapshot", {"session_id": 1, "recorder": "FAST"}),
            ("read", {"session_id": 1, "recorder": "SLOW"}),
        ):
            response = self.client.post(f"{_FLIGHT}/{endpoint}", json=body)
            if endpoint == "read":
                self.assertEqual(response.status_code, 409)
            else:
                self.assertEqual(response.json()["result"]["outcome"], "DEVICE_ERROR")

        self.clock.advance(700)
        # No motion-status polling is needed to finalize the virtual test.
        completed = self.status()
        self.assertEqual(completed["capture"]["test_state"], "COMPLETED")
        self.assertTrue(completed["capture"]["associated"])
        self.assertFalse(completed["capture"]["active"])
        self.assertTrue(completed["fast"]["frozen"])
        self.assertTrue(completed["slow"]["frozen"])
        self.assertEqual(completed["capture"]["excitation_started_at_us"], 1_200_000)
        fast, slow = self.read("FAST"), self.read("SLOW")
        self.assertEqual(fast["sample_count"], 1001)
        self.assertEqual(slow["sample_count"], 201)
        self.assertEqual(fast["motion_capture"], completed["capture"])
        self.assertEqual(slow["motion_capture"], completed["capture"])
        self.assertEqual(fast["time_series"]["origin_timestamp_us"], 1_000_000)
        command = next(
            channel
            for channel in slow["time_series"]["channels"]
            if channel["name"] == "command_velocity"
        )
        self.assertEqual(command["values"][0], 0)
        self.assertEqual(command["values"][40], 0.1)
        self.assertEqual(command["values"][140], 0)

        # A plain test leaves previous frozen capture identity intact.
        self.assertEqual(
            self.client.post(
                f"{_MOTION}/start", json={"session_id": 1, "config": _CONFIG}
            ).status_code,
            200,
        )
        self.assertEqual(self.read("FAST"), fast)
        self.client.post(f"{_FLIGHT}/rearm", json={"session_id": 1, "confirm_discard": True})
        self.assertFalse(self.status()["capture"]["associated"])

    def test_abort_before_excitation_preserves_terminal_context_without_marker(self) -> None:
        self.start_capture()
        self.clock.advance(100)
        self.client.post(f"{_MOTION}/abort", json={"session_id": 1})
        capture = self.read("FAST")
        context = capture["motion_capture"]
        self.assertEqual(context["test_state"], "ABORTED")
        self.assertEqual(context["abort_reason"], "OPERATOR_REQUEST")
        self.assertEqual(context["elapsed_ms"], 100)
        self.assertIsNone(context["excitation_started_at_us"])
        self.assertEqual(capture["sample_count"], 101)
        # Rejected request cannot discard the previous recording.
        response = self.client.post(
            f"{_MOTION}/start", json={**_CAPTURE, "config": {**_CONFIG, "excitation_ms": 0}}
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.read("FAST"), capture)

    def test_long_capture_retains_only_bounded_tail_and_wraps_clock(self) -> None:
        self.clock.now_ns = (0x100000000 - 100_000) * 1000
        self.start_capture(config={**_CONFIG, "excitation_ms": 7500})
        self.clock.advance(8000)
        # Direct download performs its own status preflight and finalizes the demo.
        fast, slow = self.read("FAST"), self.read("SLOW")
        self.assertEqual(fast["sample_count"], 3200)
        self.assertEqual(slow["sample_count"], 1300)
        self.assertEqual(fast["motion_capture"]["excitation_started_at_us"], 100_000)
        self.assertEqual(fast["time_series"]["origin_timestamp_us"], 4_701_000)
        self.assertEqual(slow["time_series"]["origin_timestamp_us"], 1_405_000)
        self.assertEqual(fast["time_series"]["elapsed_us"][-1], 3_199_000)
        self.assertEqual(slow["time_series"]["elapsed_us"][-1], 6_495_000)

    def test_flight_status_failure_does_not_submit_start_or_retry(self) -> None:
        problem = TransactionResponse(
            (), TerminalResponse("GET_FLIGHT_STATUS", 0, "INTERNAL_ERROR")
        )
        with patch.object(self.transport, "execute", return_value=problem) as execute:
            response = self.client.post(f"{_MOTION}/start", json=_CAPTURE)
            self.assertEqual(response.status_code, 502)
            self.assertEqual(response.json()["detail"]["kind"], "STATUS_UNAVAILABLE")
            execute.assert_awaited_once_with("GET_FLIGHT_STATUS", timeout_s=3.0)
        self.assertTrue(self.status()["fast"]["frozen"])

    def test_lost_start_terminal_never_retries_and_capture_survives_reconnect(self) -> None:
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            response = await original(command, timeout_s=timeout_s)
            if command == _START + " capture=1":
                raise TransportTimeoutError("Terminal lost after capture start")
            return response

        with patch.object(self.transport, "execute", side_effect=execute) as mocked:
            response = self.client.post(f"{_MOTION}/start", json=_CAPTURE)
            self.assertEqual(response.status_code, 504)
            self.assertEqual(response.json()["detail"]["kind"], "COMMAND_OUTCOME_UNKNOWN")
            self.assertEqual(mocked.await_count, 3)
        self.client.post(f"{_SESSION}/disconnect")
        self.assertEqual(self.client.post(f"{_SESSION}/connect").json()["active_session_id"], 2)
        self.assertTrue(self.status(2)["capture"]["active"])
        self.clock.advance(1000)
        self.assertEqual(self.read("FAST", 2)["motion_capture"]["test_state"], "COMPLETED")


class MotionCaptureMetadataTests(unittest.TestCase):
    def test_legacy_or_incomplete_capture_contract_never_submits_start(self) -> None:
        for missing in ("R2", "DUMP_SLOW", "S timestamp"):
            with self.subTest(missing=missing):
                device = TuningDemoDevice(clock_ns=_ManualClock())

                def respond(
                    command: str, *, missing: str = missing, device: TuningDemoDevice = device
                ) -> list[str]:
                    records = list(device.respond(command))
                    if command == "GET_RECORD_SCHEMAS":
                        metadata = records[:-1]
                        if missing == "R2":
                            metadata = [item for item in metadata if ",R,2," not in item]
                            metadata.extend(
                                item for item in flight_demo_metadata() if ",R,1," in item
                            )
                        if missing == "S timestamp":
                            metadata = [
                                item.replace("S,1,0,timestamp_us,UINT32,us", "S,1,0,time,UINT32,us")
                                for item in metadata
                            ]
                        return [*metadata, f"OK GET_RECORD_SCHEMAS {len(metadata)}"]
                    if command == "GET_COMMANDS" and missing == "DUMP_SLOW":
                        commands = [item for item in records[:-1] if ",DUMP_SLOW," not in item]
                        return [*commands, f"OK GET_COMMANDS {len(commands)}"]
                    return records

                transport = ReplayTransport(respond)
                with TestClient(create_app(lambda transport=transport: transport)) as client:
                    client.post(f"{_SESSION}/connect")
                    with patch.object(transport, "execute", wraps=transport.execute) as execute:
                        response = client.post(f"{_MOTION}/start", json=_CAPTURE)
                        self.assertEqual(response.status_code, 409)
                        execute.assert_not_awaited()
                    # Ordinary profile still uses the original wire command.
                    response = client.post(
                        f"{_MOTION}/start", json={"session_id": 1, "config": _CONFIG}
                    )
                    self.assertEqual(response.json()["result"]["outcome"], "ACKNOWLEDGED")
