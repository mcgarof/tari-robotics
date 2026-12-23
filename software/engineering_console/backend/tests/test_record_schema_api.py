"""HTTP projection and recovery of connection-scoped record schemas."""

import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from tari_engineering.session_api import create_app
from tari_engineering.transport.demo import create_demo_transport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

_COMMAND_PATH = "/api/v1/session/commands/execute"
_RETRY_PATH = "/api/v1/session/record-schemas/retry"


class RecordSchemaApiTests(unittest.TestCase):
    def test_demo_projects_fields_units_booleans_and_symbols(self) -> None:
        with TestClient(create_app()) as client:
            active = client.post("/api/v1/session/connect").json()
            registry = active["current_record_schema_registry"]
            self.assertEqual(registry["format_version"], 1)
            self.assertEqual(
                {schema["record_type"] for schema in registry["schemas"]},
                {"C", "P", "Q", "F", "S", "R"},
            )

            response = client.post(
                _COMMAND_PATH, json={"session_id": 1, "command": "GET_CAN_STATS"}
            )
            self.assertEqual(response.status_code, 200)
            result = response.json()
            details = result["record_interpretations"]
            self.assertEqual(len(details), result["record_count"])
            for raw, detail in zip(result["records"], details, strict=True):
                self.assertEqual(detail["status"], "DECODED")
                self.assertEqual(detail["decoded"]["raw"], raw)
                self.assertIsNone(detail["error"])
            self.assertEqual(
                details[0]["decoded"]["fields"][0],
                {
                    "name": "timestamp_us",
                    "wire_type": "UINT32",
                    "unit": "us",
                    "value": 100,
                    "symbolic_name": None,
                },
            )
            self.assertIs(details[1]["decoded"]["fields"][0]["value"], True)
            self.assertEqual(details[2]["decoded"]["fields"][0]["symbolic_name"], "LEFT_ENCODER")
            self.assertEqual(details[6]["decoded"]["fields"][0]["symbolic_name"], "BUS_VOLTAGE")
            self.assertEqual(client.get("/api/v1/session").json(), active)

            offline = client.post("/api/v1/session/disconnect").json()
            self.assertIsNone(offline["current_record_schema_registry"])
            self.assertEqual(offline["retained_session_id"], 1)

    def test_demo_flight_status_is_decoded_without_side_effects(self) -> None:
        with TestClient(create_app()) as client:
            active = client.post("/api/v1/session/connect").json()
            self.assertIn("GET_FLIGHT_STATUS", active["permitted_commands"])
            response = client.post(
                _COMMAND_PATH, json={"session_id": 1, "command": "GET_FLIGHT_STATUS"}
            )
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result["record_count"], 1)
            self.assertEqual(result["records"], ["R,1,1,3200,3200,1,1300,1300"])
            detail = result["record_interpretations"][0]
            self.assertEqual(detail["status"], "DECODED")
            values = {field["name"]: field["value"] for field in detail["decoded"]["fields"]}
            self.assertIs(values["fast_frozen"], True)
            self.assertIs(values["slow_frozen"], True)
            for recorder, prefix in (("FAST", "fast"), ("SLOW", "slow")):
                with self.subTest(recorder=recorder):
                    dump = client.post(
                        "/api/v1/session/flight-recorder/read",
                        json={"session_id": 1, "recorder": recorder},
                    )
                    self.assertEqual(dump.status_code, 200)
                    self.assertEqual(dump.json()["sample_count"], values[f"{prefix}_sample_count"])
                    self.assertEqual(values[f"{prefix}_sample_count"], values[f"{prefix}_capacity"])
            second = client.post(
                _COMMAND_PATH, json={"session_id": 1, "command": "GET_FLIGHT_STATUS"}
            )
            self.assertEqual(second.status_code, 200)
            self.assertEqual(second.json()["records"], result["records"])
            self.assertEqual(client.get("/api/v1/session").json(), active)

    def test_mixed_records_preserve_order_and_terminal_result(self) -> None:
        transport = create_demo_transport()
        records = (
            "C,1,100,1,0,0,0,1,0,0,0,0,0,0",
            "C,9,100",
            "C,1,not-a-number",
            "OTHER,1,7",
            "Q,1,99,1,0,0,0,0,0",
        )
        with TestClient(create_app(lambda: transport)) as client:
            active = client.post("/api/v1/session/connect").json()
            for reason in (None, "UNAVAILABLE"):
                with self.subTest(reason=reason):
                    transaction = TransactionResponse(
                        records, TerminalResponse("GET_CAN_STATS", len(records), reason)
                    )
                    with patch.object(transport, "execute", return_value=transaction):
                        response = client.post(
                            _COMMAND_PATH,
                            json={"session_id": 1, "command": "GET_CAN_STATS"},
                        )
                    self.assertEqual(response.status_code, 200)
                    result = response.json()
                    self.assertIs(result["ok"], reason is None)
                    self.assertEqual(result["error_reason"], reason)
                    self.assertEqual(result["records"], list(records))
                    details = result["record_interpretations"]
                    self.assertEqual(
                        [detail["status"] for detail in details],
                        [
                            "DECODED",
                            "UNKNOWN_SCHEMA",
                            "INVALID_RECORD",
                            "UNKNOWN_SCHEMA",
                            "DECODED",
                        ],
                    )
                    self.assertIsNone(details[1]["decoded"])
                    self.assertIsNone(details[1]["error"])
                    self.assertIsNone(details[2]["decoded"])
                    self.assertIn("Field count mismatch", details[2]["error"])
                    self.assertEqual(details[4]["decoded"]["fields"][0]["value"], 99)
                    self.assertIsNone(details[4]["decoded"]["fields"][0]["symbolic_name"])
                    self.assertEqual(client.get("/api/v1/session").json(), active)

    def test_degraded_session_keeps_raw_records_and_allows_manual_retry(self) -> None:
        transport = create_demo_transport()
        original_execute = transport.execute

        async def execute_with_schema_error(
            command: str, *, timeout_s: float
        ) -> TransactionResponse:
            if command == "GET_RECORD_SCHEMAS":
                return TransactionResponse((), TerminalResponse(command, 0, "UNAVAILABLE"))
            return await original_execute(command, timeout_s=timeout_s)

        with TestClient(create_app(lambda: transport)) as client:
            with patch.object(transport, "execute", side_effect=execute_with_schema_error):
                active = client.post("/api/v1/session/connect").json()
            self.assertEqual(active["state"], "DEGRADED")
            self.assertIsNone(active["current_record_schema_registry"])

            result = client.post(
                _COMMAND_PATH, json={"session_id": 1, "command": "GET_CAN_STATS"}
            ).json()
            self.assertTrue(result["ok"])
            self.assertEqual(len(result["records"]), 7)
            self.assertEqual(
                {detail["status"] for detail in result["record_interpretations"]},
                {"SCHEMA_UNAVAILABLE"},
            )
            with patch.object(transport, "execute", wraps=original_execute) as execute:
                self.assertEqual(client.post(_RETRY_PATH, json={"session_id": 2}).status_code, 409)
                execute.assert_not_awaited()
                recovered = client.post(_RETRY_PATH, json={"session_id": 1})
                self.assertEqual(recovered.status_code, 200)
                execute.assert_awaited_once()

            state = recovered.json()
            self.assertEqual(state["active_session_id"], 1)
            self.assertEqual(state["state"], "READY")
            self.assertIsNotNone(state["current_record_schema_registry"])
            self.assertEqual(state["current_parameter_values"], active["current_parameter_values"])
            self.assertEqual(client.post(_RETRY_PATH, json={"session_id": 1}).status_code, 409)

            result = client.post(
                _COMMAND_PATH, json={"session_id": 1, "command": "GET_CAN_STATS"}
            ).json()
            self.assertEqual(result["record_interpretations"][0]["status"], "DECODED")

    def test_retry_rejects_bad_body_and_disconnected_session(self) -> None:
        with TestClient(create_app()) as client:
            for body in ({}, {"session_id": True}, {"session_id": 0}, {"session_id": "1"}):
                with self.subTest(body=body):
                    self.assertEqual(client.post(_RETRY_PATH, json=body).status_code, 422)
            self.assertEqual(client.post(_RETRY_PATH, json={"session_id": 1}).status_code, 409)

    def test_reconnect_without_schema_does_not_expose_old_registry(self) -> None:
        first = create_demo_transport()
        second = create_demo_transport()
        original_execute = second.execute

        async def execute_without_schema(command: str, *, timeout_s: float) -> TransactionResponse:
            result = await original_execute(command, timeout_s=timeout_s)
            if command != "GET_COMMANDS":
                return result
            records = tuple(
                record for record in result.records if ",GET_RECORD_SCHEMAS," not in record
            )
            return TransactionResponse(records, TerminalResponse(command, len(records)))

        transports = iter((first, second))
        with TestClient(create_app(lambda: next(transports))) as client:
            self.assertIsNotNone(
                client.post("/api/v1/session/connect").json()["current_record_schema_registry"]
            )
            client.post("/api/v1/session/disconnect")
            with patch.object(second, "execute", side_effect=execute_without_schema):
                active = client.post("/api/v1/session/connect").json()
            self.assertEqual(active["state"], "READY")
            self.assertEqual(active["active_session_id"], 2)
            self.assertIsNone(active["current_record_schema_registry"])
            result = client.post(
                _COMMAND_PATH, json={"session_id": 2, "command": "GET_CAN_STATS"}
            ).json()
            self.assertEqual(result["record_interpretations"][0]["status"], "SCHEMA_UNAVAILABLE")
            self.assertEqual(client.post(_RETRY_PATH, json={"session_id": 2}).status_code, 409)
