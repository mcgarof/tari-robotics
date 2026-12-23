"""Explicit HTTP lifecycle actions and safe offline exercising of the workflow."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tari_engineering.session_api import create_app, create_tuning_demo_app
from tari_engineering.transport.demo import create_demo_transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommunicationError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.tuning_demo import TuningDemoDevice

_SESSION = "/api/v1/session"
_ROOT = f"{_SESSION}/flight-recorder"
_REARM = {"session_id": 1, "confirm_discard": True}
_SNAPSHOT = {"session_id": 1, "recorder": "FAST"}


class FlightRecorderLifecycleApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.transport = TuningDemoDevice().create_transport()
        self.client = self.enterContext(TestClient(create_app(lambda: self.transport)))
        self.active = self.client.post(f"{_SESSION}/connect").json()

    def test_rearm_clears_both_and_snapshot_is_independent(self) -> None:
        response = self.client.post(f"{_ROOT}/rearm", json=_REARM)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["session_id"], 1)
        self.assertEqual(result["result"]["action"], "REARM_FLIGHT")
        self.assertEqual(result["result"]["outcome"], "VERIFIED")
        status = result["result"]["status"]
        self.assertEqual(status["fast"], {"frozen": False, "sample_count": 0, "capacity": 3200})
        self.assertEqual(status["slow"], {"frozen": False, "sample_count": 0, "capacity": 1300})
        self.assertEqual(self.client.post(f"{_ROOT}/read", json=_SNAPSHOT).status_code, 409)

        response = self.client.post(f"{_ROOT}/snapshot", json=_SNAPSHOT)
        self.assertEqual(response.status_code, 200)
        status = response.json()["result"]["status"]
        self.assertTrue(status["fast"]["frozen"])
        self.assertFalse(status["slow"]["frozen"])
        result = self.client.post(f"{_ROOT}/read", json=_SNAPSHOT).json()
        self.assertEqual(result["sample_count"], 0)
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_snapshot_preserves_existing_capture(self) -> None:
        response = self.client.post(f"{_ROOT}/snapshot", json={**_SNAPSHOT, "recorder": "SLOW"})
        self.assertEqual(response.status_code, 200)
        result = response.json()["result"]
        self.assertEqual(result["outcome"], "VERIFIED")
        self.assertEqual(result["status"]["slow"]["sample_count"], 1300)
        self.assertEqual(result["status"]["fast"]["sample_count"], 3200)

    def test_confirmation_requires_actual_boolean_true_and_strict_body(self) -> None:
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as mocked:
            for body in (
                {"session_id": 1},
                {**_REARM, "confirm_discard": False},
                {**_REARM, "confirm_discard": 1},
                {**_REARM, "confirm_discard": "true"},
                {**_REARM, "command": "CLEAR_FLIGHT"},
                {**_REARM, "session_id": True},
            ):
                with self.subTest(body=body):
                    self.assertEqual(self.client.post(f"{_ROOT}/rearm", json=body).status_code, 422)
            self.assertEqual(
                self.client.post(
                    f"{_ROOT}/snapshot", json={**_SNAPSHOT, "recorder": "BOTH"}
                ).status_code,
                422,
            )
            self.assertEqual(
                self.client.post(f"{_ROOT}/rearm", json={**_REARM, "session_id": 2}).status_code,
                409,
            )
            mocked.assert_not_awaited()

    def test_generic_command_console_still_refuses_all_mutations(self) -> None:
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as mocked:
            for command in ("REARM_FLIGHT", "CLEAR_FLIGHT", "SNAPSHOT_FAST", "SNAPSHOT_SLOW"):
                response = self.client.post(
                    f"{_SESSION}/commands/execute", json={"session_id": 1, "command": command}
                )
                self.assertEqual(response.status_code, 403)
            mocked.assert_not_awaited()

    def test_busy_before_action_is_not_admitted(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportBusyError("busy")
        ) as mocked:
            self.assertEqual(self.client.post(f"{_ROOT}/rearm", json=_REARM).status_code, 503)
            mocked.assert_awaited_once()
        self.assertEqual(self.client.get(_SESSION).json(), self.active)

    def test_fatal_action_timeout_revokes_readiness_without_retry(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportTimeoutError("lost terminal")
        ) as mocked:
            self.assertEqual(self.client.post(f"{_ROOT}/rearm", json=_REARM).status_code, 504)
            mocked.assert_awaited_once()
        self.assertEqual(self.client.get(_SESSION).json()["state"], "FAILED")

    def test_fatal_readback_failure_revokes_readiness_without_retry(self) -> None:
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_FLIGHT_STATUS":
                raise TransportCommunicationError("link lost after ack")
            return await original(command, timeout_s=timeout_s)

        with patch.object(self.transport, "execute", side_effect=execute) as mocked:
            response = self.client.post(f"{_ROOT}/rearm", json=_REARM)
            self.assertEqual(response.status_code, 502)
            self.assertEqual(mocked.await_count, 2)
        self.assertEqual(self.client.get(_SESSION).json()["state"], "FAILED")

    def test_busy_readback_is_not_a_rejected_action(self) -> None:
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_FLIGHT_STATUS":
                raise TransportBusyError("busy after ack")
            return await original(command, timeout_s=timeout_s)

        with patch.object(self.transport, "execute", side_effect=execute) as mocked:
            result = self.client.post(f"{_ROOT}/rearm", json=_REARM)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["result"]["outcome"], "READBACK_FAILED")
            self.assertIsNone(result.json()["result"]["status"])
            self.assertEqual(mocked.await_count, 2)
        self.assertEqual(self.client.get(_SESSION).json(), self.active)
        status = self.client.post(f"{_ROOT}/status", json={"session_id": 1}).json()["status"]
        self.assertFalse(status["fast"]["frozen"])


class FlightRecorderLifecycleAdmissionTests(unittest.TestCase):
    def test_default_demo_remains_read_only(self) -> None:
        transport = create_demo_transport()
        with TestClient(create_app(lambda: transport)) as client:
            client.post(f"{_SESSION}/connect")
            with patch.object(transport, "execute", wraps=transport.execute) as mocked:
                self.assertEqual(client.post(f"{_ROOT}/snapshot", json=_SNAPSHOT).status_code, 409)
                self.assertEqual(client.post(f"{_ROOT}/rearm", json=_REARM).status_code, 409)
                mocked.assert_not_awaited()

    def test_signature_or_status_schema_mismatch_prevents_mutation(self) -> None:
        for variant in ("signature", "status command", "schema"):
            with self.subTest(variant=variant):
                device = TuningDemoDevice()

                def respond(
                    command: str, *, variant: str = variant, device: TuningDemoDevice = device
                ) -> list[str]:
                    records = list(device.respond(command))
                    if command == "GET_COMMANDS":
                        if variant == "signature":
                            records = [
                                item.replace(
                                    "REARM_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE",
                                    "REARM_FLIGHT,FLIGHT_RECORDER,READ_ONLY",
                                )
                                for item in records
                            ]
                        elif variant == "status command":
                            records = [
                                item for item in records[:-1] if ",GET_FLIGHT_STATUS," not in item
                            ]
                            records.append(f"OK GET_COMMANDS {len(records)}")
                    if command == "GET_RECORD_SCHEMAS" and variant == "schema":
                        records = [
                            item.replace("fast_capacity,UINT32,count", "fast_capacity,UINT32,bytes")
                            for item in records
                        ]
                    return records

                transport = ReplayTransport(respond)
                with TestClient(create_app(lambda transport=transport: transport)) as client:
                    client.post(f"{_SESSION}/connect")
                    with patch.object(transport, "execute", wraps=transport.execute) as mocked:
                        self.assertEqual(
                            client.post(f"{_ROOT}/rearm", json=_REARM).status_code, 409
                        )
                        mocked.assert_not_awaited()

    def test_mutable_demo_state_survives_reconnect_but_not_a_new_app(self) -> None:
        with TestClient(create_tuning_demo_app()) as client:
            client.post(f"{_SESSION}/connect")
            client.post(f"{_ROOT}/rearm", json=_REARM)
            client.post(f"{_SESSION}/disconnect")
            client.post(f"{_SESSION}/connect")
            self.assertEqual(client.post(f"{_ROOT}/rearm", json=_REARM).status_code, 409)
            status = client.post(f"{_ROOT}/status", json={"session_id": 2}).json()["status"]
            self.assertFalse(status["fast"]["frozen"])
        with TestClient(create_tuning_demo_app()) as client:
            client.post(f"{_SESSION}/connect")
            status = client.post(f"{_ROOT}/status", json={"session_id": 1}).json()["status"]
            self.assertTrue(status["fast"]["frozen"])
            self.assertEqual(status["fast"]["sample_count"], 3200)
