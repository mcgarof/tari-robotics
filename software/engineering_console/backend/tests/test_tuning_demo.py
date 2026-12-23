"""Stateful demo through the real replay framing and HTTP tuning path."""

import unittest

from fastapi.testclient import TestClient

from tari_engineering.protocol.control_parameters_parser import parse_parameter_values
from tari_engineering.session_api import create_tuning_demo_app
from tari_engineering.transport.errors import TransportTimeoutError
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.tuning_demo import TuningDemoDevice

_SESSION = "/api/v1/session"
_APPLY = f"{_SESSION}/parameters/apply"


def observed_values(session: dict) -> dict[str, float]:
    values = session["current_parameter_values"]["values"]
    return {item["name"]: item["value"] for item in values}


class TuningDemoApiTests(unittest.TestCase):
    def test_batch_and_partial_updates_persist_across_connections(self) -> None:
        with TestClient(create_tuning_demo_app()) as client:
            active = client.post(f"{_SESSION}/connect").json()
            self.assertEqual(active["state"], "READY")
            self.assertEqual(active["firmware_info"]["firmware_revision"], "demo-tuning")
            self.assertEqual(len(active["parameter_registry"]["descriptors"]), 9)
            initial = observed_values(active)
            self.assertEqual(initial["maxTorque"], 5.0)
            response = client.post(
                _APPLY,
                json={
                    "session_id": 1,
                    "updates": [
                        {"name": "maxTorque", "value": 7},
                        {"name": "kpBalance", "value": 1.23456789},
                    ],
                },
            )
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result["outcome"], "READBACK_COMPLETE")
            # The actual simulator stores float32, then serializes six decimals.
            expected = {**initial, "maxTorque": 7.0, "kpBalance": 1.234568}
            self.assertEqual(observed_values(result["session"]), expected)

            result = client.post(
                _APPLY,
                json={"session_id": 1, "updates": [{"name": "kdBalance", "value": 0.125}]},
            ).json()
            expected["kdBalance"] = 0.125
            self.assertEqual(observed_values(result["session"]), expected)
            client.post(f"{_SESSION}/disconnect")
            active = client.post(f"{_SESSION}/connect").json()
            self.assertEqual(active["active_session_id"], 2)
            self.assertEqual(observed_values(active), expected)
            self.assertEqual(
                client.post(
                    _APPLY,
                    json={"session_id": 1, "updates": [{"name": "maxTorque", "value": 8}]},
                ).status_code,
                409,
            )

    def test_new_app_starts_with_an_independent_device(self) -> None:
        with TestClient(create_tuning_demo_app()) as first:
            first.post(f"{_SESSION}/connect")
            first.post(
                _APPLY,
                json={"session_id": 1, "updates": [{"name": "maxTorque", "value": 9}]},
            )
            active = first.get(_SESSION).json()
            self.assertEqual(observed_values(active)["maxTorque"], 9.0)
        with TestClient(create_tuning_demo_app()) as second:
            active = second.post(f"{_SESSION}/connect").json()
            self.assertEqual(observed_values(active)["maxTorque"], 5.0)

    def test_generic_console_stays_read_only_in_tuning_demo(self) -> None:
        with TestClient(create_tuning_demo_app()) as client:
            active = client.post(f"{_SESSION}/connect").json()
            response = client.post(
                f"{_SESSION}/commands/execute",
                json={"session_id": 1, "command": "SET_PARAMS"},
            )
            self.assertEqual(response.status_code, 403)
            self.assertEqual(client.get(_SESSION).json(), active)
            response = client.post(
                f"{_SESSION}/commands/execute",
                json={"session_id": 1, "command": "GET_CAN_STATS"},
            )
            self.assertEqual(response.status_code, 200)
            result = response.json()
            self.assertEqual(result["record_count"], 7)
            self.assertEqual(
                {item["status"] for item in result["record_interpretations"]}, {"DECODED"}
            )


class TuningDemoDeviceTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_batch_is_atomic_at_simulated_device_boundary(self) -> None:
        transport = TuningDemoDevice().create_transport()
        await transport.open()
        self.addAsyncCleanup(transport.close)
        before = await transport.execute("GET_PARAMS", timeout_s=1)
        for command in (
            "SET_PARAMS kpBalance=2 maxTorque=0",
            "SET_PARAMS kpBalance=2 unknown=1",
            "SET_PARAMS kpBalance=2 kpBalance=3",
            "SET_PARAMS kpBalance=2 maxTorque=nan",
            "SET_PARAMS",
        ):
            with self.subTest(command=command):
                result = await transport.execute(command, timeout_s=1)
                self.assertFalse(result.terminal.ok)
                self.assertEqual(await transport.execute("GET_PARAMS", timeout_s=1), before)
        result = await transport.execute("SET_PARAMS kpBalance=2 maxTorque=8", timeout_s=1)
        self.assertTrue(result.terminal.ok)
        result = await transport.execute("GET_PARAMS", timeout_s=1)
        values = parse_parameter_values(result.records)
        actual = {item.name: item.value for item in values.values}
        self.assertEqual(actual["kpBalance"], 2.0)
        self.assertEqual(actual["maxTorque"], 8.0)

    async def test_device_preserves_write_if_simulated_ack_is_lost(self) -> None:
        device = TuningDemoDevice()
        slow = ReplayTransport(device.respond, latency_s=1)
        await slow.open()
        try:
            with self.assertRaises(TransportTimeoutError):
                await slow.execute("SET_PARAMS maxTorque=8", timeout_s=0.05)
        finally:
            await slow.close()

        fresh = device.create_transport()
        await fresh.open()
        self.addAsyncCleanup(fresh.close)
        result = await fresh.execute("GET_PARAMS", timeout_s=1)
        values = parse_parameter_values(result.records)
        actual = {item.name: item.value for item in values.values}
        self.assertEqual(actual["maxTorque"], 8.0)
