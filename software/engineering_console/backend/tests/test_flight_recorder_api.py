"""HTTP boundary, demo acquisition and error classification for frozen recorders."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tari_engineering.session_api import create_app
from tari_engineering.transport.demo import create_demo_transport, demo_responses
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommunicationError,
    TransportTimeoutError,
)
from tari_engineering.transport.flight_demo import flight_demo_metadata
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

_SESSION = "/api/v1/session"
_READ = f"{_SESSION}/flight-recorder/read"
_BODY = {"session_id": 1, "recorder": "FAST"}


class FlightRecorderApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.transport = create_demo_transport()
        self.client = self.enterContext(TestClient(create_app(lambda: self.transport)))
        self.active = self.client.post(f"{_SESSION}/connect").json()
        self.assertEqual(self.active["state"], "READY")

    def test_demo_fast_dump_is_complete_with_raw_and_normalized_data(self) -> None:
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            response = self.client.post(_READ, json=_BODY)
            execute.assert_awaited_once_with("DUMP_FAST", timeout_s=60.0)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["session_id"], 1)
        self.assertEqual(result["recorder"], "FAST")
        self.assertEqual(result["sample_count"], 3200)
        self.assertEqual(len(result["raw_records"]), 3200)
        self.assertTrue(result["raw_records"][0].startswith("F,1,"))
        series = result["time_series"]
        self.assertEqual((series["record_type"], series["record_version"]), ("F", 1))
        self.assertEqual(series["elapsed_us"][0], 0)
        self.assertEqual(series["elapsed_us"][-1], 3_199_000)
        self.assertEqual(len(series["channels"]), 8)
        self.assertTrue(all(len(channel["values"]) == 3200 for channel in series["channels"]))
        pitch = next(channel for channel in series["channels"] if channel["name"] == "pitch")
        self.assertEqual((pitch["source_unit"], pitch["unit"]), ("mrad", "rad"))
        self.assertEqual(pitch["values"].count(None), 1)
        invalid = pitch["values"].index(None)
        self.assertEqual(result["raw_records"][invalid].split(",")[3], "-32768")
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_demo_slow_dump_exposes_command_velocity(self) -> None:
        response = self.client.post(_READ, json={**_BODY, "recorder": "SLOW"})
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["recorder"], "SLOW")
        self.assertEqual(result["sample_count"], 1300)
        series = result["time_series"]
        self.assertEqual(series["record_type"], "S")
        self.assertEqual(series["elapsed_us"][-1], 6_495_000)
        self.assertEqual(len(series["channels"]), 11)
        command = next(
            channel for channel in series["channels"] if channel["name"] == "command_velocity"
        )
        self.assertEqual(command["unit"], "m/s")
        self.assertEqual(command["values"][0], 0.0)
        self.assertEqual(command["values"][-1], 0.25)

    def test_invalid_request_or_stale_generation_does_not_send_command(self) -> None:
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            for body in (
                {"recorder": "FAST"},
                {"session_id": 1},
                {**_BODY, "session_id": True},
                {**_BODY, "session_id": "1"},
                {**_BODY, "session_id": 0},
                {**_BODY, "recorder": "fast"},
                {**_BODY, "recorder": "DUMP_FAST"},
                {**_BODY, "recorder": "FAST\nREARM_FLIGHT"},
                {**_BODY, "recorder": True},
                {**_BODY, "command": "DUMP_FAST"},
            ):
                with self.subTest(body=body):
                    self.assertEqual(self.client.post(_READ, json=body).status_code, 422)
            self.assertEqual(
                self.client.post(_READ, json={**_BODY, "session_id": 2}).status_code, 409
            )
            execute.assert_not_awaited()
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_discovery_exposes_capability_but_console_policy_remains_unchanged(self) -> None:
        capabilities = {item["capability"]: item["status"] for item in self.active["capabilities"]}
        self.assertEqual(capabilities["FLIGHT_RECORDER"], "AVAILABLE")
        self.assertNotIn("DUMP_FAST", self.active["permitted_commands"])
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            response = self.client.post(
                f"{_SESSION}/commands/execute", json={"session_id": 1, "command": "DUMP_FAST"}
            )
            self.assertEqual(response.status_code, 403)
            execute.assert_not_awaited()

    def test_empty_dump_is_successful(self) -> None:
        transaction = TransactionResponse((), TerminalResponse("DUMP_FAST", 0))
        with patch.object(self.transport, "execute", return_value=transaction):
            response = self.client.post(_READ, json=_BODY)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "session_id": 1,
                "recorder": "FAST",
                "sample_count": 0,
                "raw_records": [],
                "motion_capture": None,
                "time_series": {
                    "record_type": None,
                    "record_version": None,
                    "origin_timestamp_us": None,
                    "elapsed_us": [],
                    "channels": [],
                },
            },
        )

    def test_not_frozen_is_conflict_without_invalidating_session(self) -> None:
        transaction = TransactionResponse((), TerminalResponse("DUMP_FAST", 0, "INVALID_STATE"))
        with patch.object(self.transport, "execute", return_value=transaction) as execute:
            response = self.client.post(_READ, json=_BODY)
            execute.assert_awaited_once()
        self.assertEqual(response.status_code, 409)
        self.assertIn("not frozen", response.json()["detail"])
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_other_device_error_does_not_publish_partial_data_or_invalidate(self) -> None:
        transaction = TransactionResponse(
            ("F,1,100,0,0,0,0,0,0,0,0",), TerminalResponse("DUMP_FAST", 1, "INTERNAL_ERROR")
        )
        with patch.object(self.transport, "execute", return_value=transaction):
            response = self.client.post(_READ, json=_BODY)
        self.assertEqual(response.status_code, 502)
        self.assertIn("INTERNAL_ERROR", response.json()["detail"])
        self.assertNotIn("raw_records", response.json())
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_bad_payload_or_timeline_is_local_to_the_acquisition(self) -> None:
        for raw in (
            ("F,1,100",),
            ("F,1,100,0,0,0,0,0,0,0,0", "F,1,99,0,0,0,0,0,0,0,0"),
        ):
            with self.subTest(raw=raw):
                transaction = TransactionResponse(raw, TerminalResponse("DUMP_FAST", len(raw)))
                with patch.object(self.transport, "execute", return_value=transaction):
                    response = self.client.post(_READ, json=_BODY)
                self.assertEqual(response.status_code, 502)
                self.assertIn("Invalid flight data", response.json()["detail"])
                self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_busy_is_retryable_without_session_invalidation(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportBusyError("queue full")
        ) as execute:
            response = self.client.post(_READ, json=_BODY)
            execute.assert_awaited_once()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_timeout_invalidates_session_without_retry(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportTimeoutError("timeout")
        ) as execute:
            response = self.client.post(_READ, json=_BODY)
            execute.assert_awaited_once()
        self.assertEqual(response.status_code, 504)
        self.assertEqual(self.client.get(_SESSION).json()["state"], "FAILED")
        self.assertEqual(self.client.post(_READ, json=_BODY).status_code, 409)

    def test_transport_failure_invalidates_session(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportCommunicationError("link lost")
        ) as execute:
            response = self.client.post(_READ, json=_BODY)
            execute.assert_awaited_once()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.client.get(_SESSION).json()["state"], "FAILED")


class FlightRecorderAdmissionApiTests(unittest.TestCase):
    def test_no_active_session_or_old_generation_is_conflict(self) -> None:
        with TestClient(create_app()) as client:
            self.assertEqual(client.post(_READ, json=_BODY).status_code, 409)
            client.post(f"{_SESSION}/connect")
            client.post(f"{_SESSION}/disconnect")
            client.post(f"{_SESSION}/connect")
            self.assertEqual(client.post(_READ, json=_BODY).status_code, 409)

    def test_missing_flight_or_decoding_capability_prevents_io(self) -> None:
        for removed in ("DUMP_FAST", "GET_RECORD_SCHEMAS"):
            with self.subTest(removed=removed):
                responses = demo_responses()
                commands = [
                    record
                    for record in responses["GET_COMMANDS"][:-1]
                    if f",{removed}," not in record
                ]
                responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
                transport = ReplayTransport(responses)
                with TestClient(create_app(lambda transport=transport: transport)) as client:
                    active = client.post(f"{_SESSION}/connect").json()
                    with patch.object(transport, "execute", wraps=transport.execute) as execute:
                        self.assertEqual(client.post(_READ, json=_BODY).status_code, 409)
                        execute.assert_not_awaited()
                    self.assertEqual(client.get(_SESSION).json(), active)


class FlightCaptureDownloadApiTests(unittest.TestCase):
    def test_abort_before_excitation_preserves_context_in_dump(self) -> None:
        responses = demo_responses()
        metadata = [item for item in responses["GET_RECORD_SCHEMAS"][:-1] if ",R,1," not in item]
        metadata.extend(
            item for item in flight_demo_metadata(capture_status=True) if ",R,2," in item
        )
        responses["GET_RECORD_SCHEMAS"] = [*metadata, f"OK GET_RECORD_SCHEMAS {len(metadata)}"]
        responses["GET_FLIGHT_STATUS"] = [
            "R,2,1,3200,3200,1,1300,1300,0,1,3,1,10,100,0,0",
            "OK GET_FLIGHT_STATUS 1",
        ]
        transport = ReplayTransport(responses)
        with TestClient(create_app(lambda: transport)) as client:
            self.assertEqual(client.post(f"{_SESSION}/connect").json()["state"], "READY")
            with patch.object(transport, "execute", wraps=transport.execute) as execute:
                response = client.post(_READ, json=_BODY)
                self.assertEqual(
                    [item.args[0] for item in execute.await_args_list],
                    ["GET_FLIGHT_STATUS", "DUMP_FAST"],
                )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["sample_count"], 3200)
            self.assertEqual(
                response.json()["motion_capture"],
                {
                    "active": False,
                    "associated": True,
                    "test_state": "ABORTED",
                    "abort_reason": "OPERATOR_REQUEST",
                    "elapsed_ms": 10,
                    "duration_ms": 100,
                    "excitation_started_at_us": None,
                },
            )
