"""HTTP status contract, backward compatibility and failure handling."""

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
_STATUS = f"{_SESSION}/flight-recorder/status"
_BODY = {"session_id": 1}
_COMMAND = "GET_FLIGHT_STATUS"


class FlightRecorderStatusApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.transport = create_demo_transport()
        self.client = self.enterContext(TestClient(create_app(lambda: self.transport)))
        self.active = self.client.post(f"{_SESSION}/connect").json()
        self.assertEqual(self.active["state"], "READY")

    def test_fresh_status_has_typed_session_bound_payload(self) -> None:
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            response = self.client.post(_STATUS, json=_BODY)
            execute.assert_awaited_once_with(_COMMAND, timeout_s=3.0)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json(),
                {
                    "session_id": 1,
                    "status": {
                        "fast": {"frozen": True, "sample_count": 3200, "capacity": 3200},
                        "slow": {"frozen": True, "sample_count": 1300, "capacity": 1300},
                        "capture": None,
                    },
                },
            )
            self.assertEqual(self.client.post(_STATUS, json=_BODY).status_code, 200)
            self.assertEqual(execute.await_count, 2)
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_invalid_or_stale_generation_never_reaches_transport(self) -> None:
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            for body in (
                {},
                {"session_id": 0},
                {"session_id": True},
                {"session_id": "1"},
                {"session_id": 1.0},
                {"session_id": 1, "command": "REARM_FLIGHT"},
            ):
                with self.subTest(body=body):
                    self.assertEqual(self.client.post(_STATUS, json=body).status_code, 422)
            self.assertEqual(self.client.post(_STATUS, json={"session_id": 2}).status_code, 409)
            execute.assert_not_awaited()

    def test_invalid_payload_and_device_error_are_local(self) -> None:
        for transaction in (
            TransactionResponse(("R,1,1,2,1,0,0,1",), TerminalResponse(_COMMAND, 1)),
            TransactionResponse((), TerminalResponse(_COMMAND, 0, "INTERNAL_ERROR")),
        ):
            with self.subTest(transaction=transaction):
                with patch.object(self.transport, "execute", return_value=transaction) as execute:
                    response = self.client.post(_STATUS, json=_BODY)
                    execute.assert_awaited_once()
                self.assertEqual(response.status_code, 502)
                self.assertNotIn("status", response.json())
                self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_busy_is_local_and_not_retried(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportBusyError("queue full")
        ) as execute:
            self.assertEqual(self.client.post(_STATUS, json=_BODY).status_code, 503)
            execute.assert_awaited_once()
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_timeout_invalidates_readiness_without_retry(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportTimeoutError("timeout")
        ) as execute:
            self.assertEqual(self.client.post(_STATUS, json=_BODY).status_code, 504)
            execute.assert_awaited_once()
        self.assertEqual(self.client.get(_SESSION).json()["state"], "FAILED")
        self.assertEqual(self.client.post(_STATUS, json=_BODY).status_code, 409)

    def test_communication_failure_invalidates_readiness(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportCommunicationError("link lost")
        ) as execute:
            self.assertEqual(self.client.post(_STATUS, json=_BODY).status_code, 502)
            execute.assert_awaited_once()
        self.assertEqual(self.client.get(_SESSION).json()["state"], "FAILED")


class FlightRecorderStatusAdmissionApiTests(unittest.TestCase):
    def test_capture_status_v2_is_available_through_existing_endpoint(self) -> None:
        responses = demo_responses()
        metadata = [item for item in responses["GET_RECORD_SCHEMAS"][:-1] if ",R,1," not in item]
        metadata.extend(
            item for item in flight_demo_metadata(capture_status=True) if ",R,2," in item
        )
        responses["GET_RECORD_SCHEMAS"] = [*metadata, f"OK GET_RECORD_SCHEMAS {len(metadata)}"]
        responses[_COMMAND] = [
            "R,2,1,20,3200,1,5,1300,0,1,2,0,100,100,1,123456",
            "OK GET_FLIGHT_STATUS 1",
        ]
        transport = ReplayTransport(responses)
        with TestClient(create_app(lambda: transport)) as client:
            self.assertEqual(client.post(f"{_SESSION}/connect").json()["state"], "READY")
            response = client.post(_STATUS, json=_BODY)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json()["status"]["capture"],
                {
                    "active": False,
                    "associated": True,
                    "test_state": "COMPLETED",
                    "abort_reason": "NONE",
                    "elapsed_ms": 100,
                    "duration_ms": 100,
                    "excitation_started_at_us": 123456,
                },
            )

    def test_disconnected_or_reconnected_session_is_rejected(self) -> None:
        with TestClient(create_app()) as client:
            self.assertEqual(client.post(_STATUS, json=_BODY).status_code, 409)
            client.post(f"{_SESSION}/connect")
            client.post(f"{_SESSION}/disconnect")
            client.post(f"{_SESSION}/connect")
            self.assertEqual(client.post(_STATUS, json=_BODY).status_code, 409)

    def test_old_or_incompatible_firmware_can_still_dump(self) -> None:
        for variant in ("old", "missing schema", "wrong signature", "wrong unit"):
            with self.subTest(variant=variant):
                responses = demo_responses()
                commands = responses["GET_COMMANDS"][:-1]
                metadata = responses["GET_RECORD_SCHEMAS"][:-1]
                if variant == "old":
                    commands = [item for item in commands if f",{_COMMAND}," not in item]
                if variant in ("old", "missing schema"):
                    metadata = [item for item in metadata if ",R,1," not in item]
                elif variant == "wrong signature":
                    commands = [
                        item.replace(
                            f",{_COMMAND},FLIGHT_RECORDER,READ_ONLY,NONE",
                            f",{_COMMAND},FLIGHT_RECORDER,STATE_CHANGING,NONE",
                        )
                        for item in commands
                    ]
                else:
                    metadata = [
                        item.replace("fast_capacity,UINT32,count", "fast_capacity,UINT32,bytes")
                        for item in metadata
                    ]
                responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
                responses["GET_RECORD_SCHEMAS"] = [
                    *metadata,
                    f"OK GET_RECORD_SCHEMAS {len(metadata)}",
                ]
                transport = ReplayTransport(responses)
                with TestClient(create_app(lambda transport=transport: transport)) as client:
                    active = client.post(f"{_SESSION}/connect").json()
                    with patch.object(transport, "execute", wraps=transport.execute) as execute:
                        self.assertEqual(client.post(_STATUS, json=_BODY).status_code, 409)
                        execute.assert_not_awaited()
                    self.assertEqual(client.get(_SESSION).json(), active)
                    response = client.post(
                        f"{_SESSION}/flight-recorder/read",
                        json={**_BODY, "recorder": "SLOW"},
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["sample_count"], 1300)

    def test_status_is_independent_of_dump_capability(self) -> None:
        responses = demo_responses()
        commands = [
            item
            for item in responses["GET_COMMANDS"][:-1]
            if ",DUMP_FAST," not in item and ",DUMP_SLOW," not in item
        ]
        responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
        transport = ReplayTransport(responses)
        with TestClient(create_app(lambda: transport)) as client:
            active = client.post(f"{_SESSION}/connect").json()
            capabilities = {item["capability"]: item["status"] for item in active["capabilities"]}
            self.assertEqual(capabilities["RECORD_DECODING"], "AVAILABLE")
            self.assertNotEqual(capabilities["FLIGHT_RECORDER"], "AVAILABLE")
            self.assertEqual(client.post(_STATUS, json=_BODY).status_code, 200)
            self.assertEqual(
                client.post(
                    f"{_SESSION}/flight-recorder/read", json={**_BODY, "recorder": "FAST"}
                ).status_code,
                409,
            )

    def test_no_record_decoding_rejects_status_before_io(self) -> None:
        responses = demo_responses()
        commands = [
            item for item in responses["GET_COMMANDS"][:-1] if ",GET_RECORD_SCHEMAS," not in item
        ]
        responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
        transport = ReplayTransport(responses)
        with TestClient(create_app(lambda: transport)) as client:
            client.post(f"{_SESSION}/connect")
            with patch.object(transport, "execute", wraps=transport.execute) as execute:
                self.assertEqual(client.post(_STATUS, json=_BODY).status_code, 409)
                execute.assert_not_awaited()
