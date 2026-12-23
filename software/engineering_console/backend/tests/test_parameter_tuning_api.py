"""HTTP boundary tests for one-shot parameter tuning and reconciliation."""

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
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

_APPLY = "/api/v1/session/parameters/apply"
_RETRY = "/api/v1/session/parameters/retry"
_BODY = {"session_id": 1, "updates": [{"name": "maxTorque", "value": 7.0}]}
_WRITE = "SET_PARAMS maxTorque=7"


class TuningDevice:
    """Stateful test double; the requested and observed value may differ."""

    def __init__(self) -> None:
        self.transport = create_demo_transport()
        self._execute = self.transport.execute
        self.value = 5.0
        self.calls: list[str] = []
        self.write_error: str | None = None
        self.write_failure: Exception | None = None
        self.read_failure: Exception | None = None
        self.read_error = False

    async def execute(self, command: str, *, timeout_s: float) -> TransactionResponse:
        self.calls.append(command)
        if command == "GET_COMMANDS":
            original = await self._execute(command, timeout_s=timeout_s)
            records = (
                *original.records,
                "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS",
            )
            return TransactionResponse(records, TerminalResponse(command, len(records)))
        if command == _WRITE:
            if self.write_error:
                return TransactionResponse((), TerminalResponse("SET_PARAMS", 0, self.write_error))
            if isinstance(self.write_failure, TransportBusyError):
                raise self.write_failure
            self.value = 6.5
            if self.write_failure:
                raise self.write_failure
            return TransactionResponse((), TerminalResponse("SET_PARAMS", 0))
        if command == "GET_PARAMS":
            if self.read_failure:
                raise self.read_failure
            if self.read_error:
                return TransactionResponse((), TerminalResponse(command, 0, "INTERNAL_ERROR"))
            return TransactionResponse(
                (f"PARAMS maxTorque={self.value:.6f}",), TerminalResponse(command, 1)
            )
        return await self._execute(command, timeout_s=timeout_s)


class ParameterTuningApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.device = TuningDevice()
        self.enterContext(
            patch.object(self.device.transport, "execute", side_effect=self.device.execute)
        )
        self.client = self.enterContext(TestClient(create_app(lambda: self.device.transport)))
        self.active = self.client.post("/api/v1/session/connect").json()
        self.assertEqual(self.active["parameter_freshness"], "VALID")
        self.device.calls.clear()

    def test_readback_complete_returns_observed_not_requested_values(self) -> None:
        response = self.client.post(_APPLY, json=_BODY)
        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["outcome"], "READBACK_COMPLETE")
        self.assertTrue(result["write_ok"])
        self.assertIsNone(result["write_error_reason"])
        self.assertEqual(self.device.calls, [_WRITE, "GET_PARAMS"])
        state = result["session"]
        self.assertEqual(state["parameter_freshness"], "VALID")
        self.assertEqual(state["current_parameter_values"]["values"][0]["value"], 6.5)
        self.assertEqual(
            state["current_record_schema_registry"],
            self.active["current_record_schema_registry"],
        )
        self.assertEqual(self.client.get("/api/v1/session").json(), state)

    def test_atomic_rejection_preserves_confirmed_values(self) -> None:
        self.device.write_error = "INVALID_STATE"
        result = self.client.post(_APPLY, json=_BODY).json()
        self.assertEqual(result["outcome"], "WRITE_REJECTED")
        self.assertFalse(result["write_ok"])
        self.assertEqual(result["write_error_reason"], "INVALID_STATE")
        self.assertEqual(result["session"], self.active)
        self.assertEqual(self.device.calls, [_WRITE])

    def test_uncertain_write_requires_read_only_retry(self) -> None:
        self.device.write_error = "INTERNAL_ERROR"
        result = self.client.post(_APPLY, json=_BODY).json()
        self.assertEqual(result["outcome"], "WRITE_UNCERTAIN")
        self.assertEqual(result["session"]["parameter_freshness"], "STALE")
        self.assertIsNone(result["session"]["current_parameter_values"])
        self.assertEqual(self.client.post(_APPLY, json=_BODY).status_code, 409)
        self.assertEqual(self.device.calls, [_WRITE])
        retry = self.client.post(_RETRY, json={"session_id": 1})
        self.assertEqual(retry.status_code, 200)
        self.assertEqual(retry.json()["parameter_freshness"], "VALID")
        self.assertEqual(self.device.calls, [_WRITE, "GET_PARAMS"])

    def test_acknowledged_write_with_failed_readback_recovers_without_rewrite(self) -> None:
        self.device.read_error = True
        result = self.client.post(_APPLY, json=_BODY).json()
        self.assertEqual(result["outcome"], "READBACK_FAILED")
        self.assertTrue(result["write_ok"])
        self.assertEqual(result["readback_failure_kind"], "DEVICE_ERROR")
        state = result["session"]
        self.assertEqual(state["parameter_freshness"], "STALE")
        self.assertIsNone(state["current_parameter_values"])
        self.assertEqual(
            state["last_confirmed_parameter_values"], self.active["current_parameter_values"]
        )
        self.assertEqual(self.device.calls, [_WRITE, "GET_PARAMS"])
        self.assertEqual(self.client.post(_RETRY, json={"session_id": 2}).status_code, 409)
        self.assertEqual(self.client.post(_APPLY, json=_BODY).status_code, 409)

        self.device.read_error = False
        recovered = self.client.post(_RETRY, json={"session_id": 1}).json()
        self.assertEqual(recovered["parameter_freshness"], "VALID")
        self.assertEqual(recovered["current_parameter_values"]["values"][0]["value"], 6.5)
        self.assertEqual(self.device.calls, [_WRITE, "GET_PARAMS", "GET_PARAMS"])

    def test_bad_request_or_registry_validation_never_reaches_transport(self) -> None:
        for body in (
            {"session_id": 1, "updates": []},
            {"session_id": True, "updates": _BODY["updates"]},
            {"session_id": 1, "updates": [{"name": "maxTorque", "value": True}]},
            {"session_id": 1, "updates": [{"name": "maxTorque", "value": "7"}]},
            {"session_id": 1, "updates": [{"name": "maxTorque", "value": 0}]},
            {"session_id": 1, "updates": [{"name": "unknown", "value": 7}]},
            {"session_id": 1, "updates": _BODY["updates"] * 2},
            {**_BODY, "command": "SET_PARAMS"},
        ):
            with self.subTest(body=body):
                self.assertEqual(self.client.post(_APPLY, json=body).status_code, 422)
        for token in ("NaN", "Infinity", "-Infinity", "1e309"):
            with self.subTest(token=token):
                response = self.client.post(
                    _APPLY,
                    content='{"session_id":1,"updates":[{"name":"maxTorque","value":'
                    + token
                    + "}]}",
                    headers={"Content-Type": "application/json"},
                )
                self.assertEqual(response.status_code, 422)
        self.assertEqual(self.device.calls, [])
        self.assertEqual(self.client.get("/api/v1/session").json(), self.active)

    def test_stale_session_and_non_retryable_request_never_reach_transport(self) -> None:
        self.assertEqual(self.client.post(_APPLY, json={**_BODY, "session_id": 2}).status_code, 409)
        self.assertEqual(self.client.post(_RETRY, json={"session_id": 1}).status_code, 409)
        self.assertEqual(self.client.post(_RETRY, json={"session_id": True}).status_code, 422)
        self.assertEqual(self.device.calls, [])

    def test_busy_before_write_is_not_a_readback_failure(self) -> None:
        self.device.write_failure = TransportBusyError("queue full")
        self.assertEqual(self.client.post(_APPLY, json=_BODY).status_code, 503)
        self.assertEqual(self.client.get("/api/v1/session").json(), self.active)
        self.assertEqual(self.device.calls, [_WRITE])

    def test_timeout_after_write_invalidates_without_retransmitting(self) -> None:
        self.device.write_failure = TransportTimeoutError("lost acknowledgment")
        response = self.client.post(_APPLY, json=_BODY)
        self.assertEqual(response.status_code, 504)
        self.assertEqual(self.device.value, 6.5)
        failed = self.client.get("/api/v1/session").json()
        self.assertEqual(failed["state"], "FAILED")
        self.assertEqual(failed["parameter_freshness"], "STALE")
        self.assertIsNone(failed["current_parameter_values"])
        self.assertEqual(self.client.post(_APPLY, json=_BODY).status_code, 409)
        self.assertEqual(self.device.calls, [_WRITE])

    def test_communication_failure_during_readback_invalidates_session(self) -> None:
        self.device.read_failure = TransportCommunicationError("link lost")
        response = self.client.post(_APPLY, json=_BODY)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.client.get("/api/v1/session").json()["state"], "FAILED")
        self.assertEqual(self.device.calls, [_WRITE, "GET_PARAMS"])


class ReadOnlyDemoTests(unittest.TestCase):
    def test_default_demo_cannot_write_even_with_valid_request(self) -> None:
        transport = create_demo_transport()
        with TestClient(create_app(lambda: transport)) as client:
            active = client.post("/api/v1/session/connect").json()
            with patch.object(transport, "execute", wraps=transport.execute) as execute:
                self.assertEqual(client.post(_APPLY, json=_BODY).status_code, 409)
                execute.assert_not_awaited()
            self.assertEqual(client.get("/api/v1/session").json(), active)
