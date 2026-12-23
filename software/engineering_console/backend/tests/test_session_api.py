"""HTTP boundary tests for the demo session lifecycle and DTO."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tari_engineering.session_api import create_app
from tari_engineering.transport.demo import create_demo_transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommunicationError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse


class SessionApiTests(unittest.TestCase):
    def test_demo_lifecycle_and_freshness_projection(self) -> None:
        with TestClient(create_app()) as client:
            self.assertEqual(client.get("/health").json(), {"status": "ok"})
            initial = client.get("/api/v1/session").json()
            self.assertEqual(initial["state"], "DISCONNECTED")
            self.assertEqual(initial["parameter_freshness"], "UNKNOWN")
            self.assertIsNone(initial["active_session_id"])

            response = client.post("/api/v1/session/connect")
            self.assertEqual(response.status_code, 200)
            active = response.json()
            self.assertEqual(active["state"], "READY")
            self.assertEqual(active["active_session_id"], 1)
            self.assertEqual(active["firmware_info"]["firmware_revision"], "demo")
            self.assertEqual(active["parameter_freshness"], "VALID")
            self.assertIsNotNone(active["current_parameter_values"])
            self.assertIsNone(active["retained_session_id"])
            self.assertEqual(
                next(
                    item["status"]
                    for item in active["capabilities"]
                    if item["capability"] == "PARAMETER_TUNING"
                ),
                "UNSUPPORTED",
            )

            offline = client.post("/api/v1/session/disconnect").json()
            self.assertEqual(offline["state"], "DISCONNECTED")
            self.assertEqual(offline["parameter_freshness"], "STALE")
            self.assertIsNone(offline["active_session_id"])
            self.assertEqual(offline["retained_session_id"], 1)
            self.assertIsNone(offline["current_parameter_values"])
            self.assertEqual(
                offline["last_confirmed_parameter_values"], active["current_parameter_values"]
            )
            second = client.post("/api/v1/session/connect").json()
            self.assertEqual(second["active_session_id"], 2)

    def test_duplicate_connect_is_http_conflict(self) -> None:
        with TestClient(create_app()) as client:
            connected = client.post("/api/v1/session/connect").json()
            self.assertEqual(client.post("/api/v1/session/connect").status_code, 409)
            self.assertEqual(client.get("/api/v1/session").json(), connected)

    def test_expected_discovery_failure_is_explicit_session_state(self) -> None:
        with TestClient(create_app(lambda: ReplayTransport({}))) as client:
            response = client.post("/api/v1/session/connect")
            self.assertEqual(response.status_code, 200)
            failed = response.json()
            self.assertEqual(failed["state"], "FAILED")
            self.assertIsNone(failed["active_session_id"])
            self.assertEqual(failed["retained_session_id"], 1)
            self.assertIsNotNone(failed["issue"])
            self.assertEqual(client.get("/health").json(), {"status": "ok"})

    def test_lifespan_closes_owned_transport_and_new_app_is_isolated(self) -> None:
        transport = create_demo_transport()
        app = create_app(lambda: transport)
        with patch.object(transport, "close", wraps=transport.close) as close:
            with TestClient(app) as client:
                self.assertEqual(client.post("/api/v1/session/connect").json()["state"], "READY")
            close.assert_awaited_once()
        self.assertEqual(app.state.session_manager.view.state.value, "DISCONNECTED")
        with TestClient(create_app()) as other:
            self.assertEqual(other.get("/api/v1/session").json()["state"], "DISCONNECTED")


_COMMAND_PATH = "/api/v1/session/commands/execute"


class CommandApiTests(unittest.TestCase):
    def test_completed_demo_command_returns_transaction_without_changing_session(self) -> None:
        with TestClient(create_app()) as client:
            active = client.post("/api/v1/session/connect").json()
            response = client.post(
                _COMMAND_PATH,
                json={"session_id": active["active_session_id"], "command": "GET_CAN_STATS"},
            )
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result["session_id"], 1)
            self.assertEqual(result["command_id"], "GET_CAN_STATS")
            self.assertTrue(result["ok"])
            self.assertEqual(result["record_count"], 7)
            self.assertEqual(len(result["records"]), 7)
            self.assertTrue(result["records"][0].startswith("C,1,"))
            self.assertIsNone(result["error_reason"])
            self.assertEqual(client.get("/api/v1/session").json(), active)

    def test_invalid_request_body_never_reaches_transport(self) -> None:
        transport = create_demo_transport()
        with TestClient(create_app(lambda: transport)) as client:
            active = client.post("/api/v1/session/connect").json()
            with patch.object(transport, "execute", wraps=transport.execute) as execute:
                for body in (
                    {"command": "GET_CAN_STATS"},
                    {"session_id": 1},
                    {"session_id": 0, "command": "GET_CAN_STATS"},
                    {"session_id": True, "command": "GET_CAN_STATS"},
                    {"session_id": "1", "command": "GET_CAN_STATS"},
                    {"session_id": 1.0, "command": "GET_CAN_STATS"},
                    {"session_id": 1, "command": 12},
                    {"session_id": 1, "command": ""},
                    {"session_id": 1, "command": "A" * 33},
                    {"session_id": 1, "command": "GET_CAN_STATS", "arguments": []},
                ):
                    with self.subTest(body=body):
                        self.assertEqual(client.post(_COMMAND_PATH, json=body).status_code, 422)
                execute.assert_not_awaited()
            self.assertEqual(client.get("/api/v1/session").json(), active)

    def test_policy_denial_never_sends_or_changes_session(self) -> None:
        transport = create_demo_transport()
        with TestClient(create_app(lambda: transport)) as client:
            active = client.post("/api/v1/session/connect").json()
            with patch.object(transport, "execute", wraps=transport.execute) as execute:
                for command in (
                    "UNKNOWN_COMMAND",
                    "SET_PARAMS",
                    "CLEAR_FLIGHT",
                    "GET_PARAMS extra",
                    "GET_PARAMS\n",
                    "get_params",
                ):
                    with self.subTest(command=command):
                        response = client.post(
                            _COMMAND_PATH, json={"session_id": 1, "command": command}
                        )
                        self.assertEqual(response.status_code, 403)
                execute.assert_not_awaited()
            self.assertEqual(client.get("/api/v1/session").json(), active)

    def test_disconnected_and_previous_generation_are_rejected(self) -> None:
        first = create_demo_transport()
        second = create_demo_transport()
        transports = iter((first, second))
        body = {"session_id": 1, "command": "GET_CAN_STATS"}
        with TestClient(create_app(lambda: next(transports))) as client:
            self.assertEqual(client.post(_COMMAND_PATH, json=body).status_code, 409)
            client.post("/api/v1/session/connect")
            client.post("/api/v1/session/disconnect")
            self.assertEqual(client.post(_COMMAND_PATH, json=body).status_code, 409)
            active = client.post("/api/v1/session/connect").json()
            self.assertEqual(active["active_session_id"], 2)
            with patch.object(second, "execute", wraps=second.execute) as execute:
                self.assertEqual(client.post(_COMMAND_PATH, json=body).status_code, 409)
                execute.assert_not_awaited()
                result = client.post(_COMMAND_PATH, json={**body, "session_id": 2})
                self.assertEqual(result.status_code, 200)
                self.assertEqual(result.json()["session_id"], 2)
                execute.assert_awaited_once()

    def test_device_error_is_completed_transaction_with_partial_records(self) -> None:
        transport = create_demo_transport()
        transaction = TransactionResponse(
            ("partial record",), TerminalResponse("GET_CAN_STATS", 1, "UNAVAILABLE")
        )
        with TestClient(create_app(lambda: transport)) as client:
            active = client.post("/api/v1/session/connect").json()
            with patch.object(transport, "execute", return_value=transaction):
                response = client.post(
                    _COMMAND_PATH, json={"session_id": 1, "command": "GET_CAN_STATS"}
                )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.json(),
                {
                    "session_id": 1,
                    "command_id": "GET_CAN_STATS",
                    "ok": False,
                    "record_count": 1,
                    "error_reason": "UNAVAILABLE",
                    "records": ["partial record"],
                    "record_interpretations": [
                        {"status": "UNKNOWN_SCHEMA", "decoded": None, "error": None}
                    ],
                },
            )
            self.assertEqual(client.get("/api/v1/session").json(), active)

    def test_busy_is_service_unavailable_but_session_remains_ready(self) -> None:
        transport = create_demo_transport()
        with TestClient(create_app(lambda: transport)) as client:
            active = client.post("/api/v1/session/connect").json()
            with patch.object(transport, "execute", side_effect=TransportBusyError("queue full")):
                response = client.post(
                    _COMMAND_PATH, json={"session_id": 1, "command": "GET_CAN_STATS"}
                )
            self.assertEqual(response.status_code, 503)
            self.assertEqual(client.get("/api/v1/session").json(), active)

    def test_transport_failure_maps_to_http_and_invalidates_session(self) -> None:
        for error, status in (
            (TransportTimeoutError("timeout"), 504),
            (TransportCommunicationError("link lost"), 502),
        ):
            with self.subTest(error=error):
                transport = create_demo_transport()
                with TestClient(create_app(lambda transport=transport: transport)) as client:
                    client.post("/api/v1/session/connect")
                    with (
                        patch.object(transport, "execute", side_effect=error),
                        patch.object(transport, "close", wraps=transport.close) as close,
                    ):
                        response = client.post(
                            _COMMAND_PATH, json={"session_id": 1, "command": "GET_CAN_STATS"}
                        )
                        close.assert_awaited_once()
                    self.assertEqual(response.status_code, status)
                    failed = client.get("/api/v1/session").json()
                    self.assertEqual(failed["state"], "FAILED")
                    self.assertIsNone(failed["active_session_id"])
                    self.assertEqual(failed["retained_session_id"], 1)
                    self.assertEqual(client.get("/health").json(), {"status": "ok"})
