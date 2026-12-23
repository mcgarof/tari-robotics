"""Exercise the stateful demo through discovery, framing and the real HTTP API."""

import unittest

from fastapi.testclient import TestClient

from tari_engineering.models.motion_test import MotionStepRequest
from tari_engineering.protocol.motion_test import build_start_motion_test_command
from tari_engineering.session_api import create_app, create_tuning_demo_app
from tari_engineering.transport.errors import TransportTimeoutError
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.tuning_demo import TuningDemoDevice

_SESSION = "/api/v1/session"
_MOTION = f"{_SESSION}/motion-test"
_CONFIG = {
    "profile": "STEP",
    "velocity": 0.1,
    "steering": 0.0,
    "baseline_ms": 200,
    "excitation_ms": 500,
    "recovery_ms": 300,
}
_START = build_start_motion_test_command(MotionStepRequest.model_validate(_CONFIG))


class ManualClock:
    """Integer nanosecond clock; advance without real sleeps."""

    def __init__(self) -> None:
        self.now_ns = 1_000_000_000

    def __call__(self) -> int:
        return self.now_ns

    def advance(self, ms: int) -> None:
        self.now_ns += ms * 1_000_000


class MotionTestDemoApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.clock = ManualClock()
        self.device = TuningDemoDevice(clock_ns=self.clock)
        self.client = self.enterContext(TestClient(create_app(self.device.create_transport)))
        self.assertEqual(self.client.post(f"{_SESSION}/connect").status_code, 200)

    def status(self, session_id: int = 1) -> dict:
        response = self.client.get(f"{_MOTION}/status", params={"session_id": session_id})
        self.assertEqual(response.status_code, 200)
        return response.json()["status"]

    def start(self, session_id: int = 1) -> None:
        response = self.client.post(
            f"{_MOTION}/start", json={"session_id": session_id, "config": _CONFIG}
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["outcome"], "ACKNOWLEDGED")

    def abort(self, session_id: int = 1) -> None:
        response = self.client.post(f"{_MOTION}/abort", json={"session_id": session_id})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["outcome"], "ACKNOWLEDGED")

    def test_full_lifecycle_using_elapsed_time_not_poll_count(self) -> None:
        initial = self.status()
        self.assertEqual(initial["selection"], "TEST")
        self.assertEqual(initial["last_command_owner"], "NONE")
        self.assertEqual(initial["state"], "IDLE")
        self.assertEqual(initial["max_duration_ms"], 10_000)
        self.start()
        running = self.status()
        self.assertEqual(running["state"], "RUNNING")
        self.assertEqual(running["last_command_owner"], "LOCAL_TEST")
        self.assertEqual(running["elapsed_ms"], 0)
        self.assertEqual(running["duration_ms"], 1_000)
        self.assertEqual(self.status(), running)
        self.clock.advance(750)
        self.assertEqual(self.status()["elapsed_ms"], 750)
        self.clock.advance(250)
        completed = self.status()
        self.assertEqual(completed["state"], "COMPLETED")
        self.assertEqual(completed["last_command_owner"], "NONE")
        self.assertEqual(completed["elapsed_ms"], 1_000)
        self.clock.advance(30_000)
        self.abort()
        self.assertEqual(self.status(), completed)
        self.start()
        self.assertEqual(self.status()["elapsed_ms"], 0)

    def test_abort_and_duplicate_start_preserve_the_current_run(self) -> None:
        self.start()
        self.clock.advance(250)
        duplicate = self.client.post(f"{_MOTION}/start", json={"session_id": 1, "config": _CONFIG})
        self.assertEqual(duplicate.status_code, 409)
        self.clock.advance(250)
        self.abort()
        aborted = self.status()
        self.assertEqual(aborted["state"], "ABORTED")
        self.assertEqual(aborted["abort_reason"], "OPERATOR_REQUEST")
        self.assertEqual(aborted["elapsed_ms"], 500)
        self.assertEqual(aborted["duration_ms"], 1_000)
        self.clock.advance(1_000)
        self.abort()
        self.assertEqual(self.status(), aborted)
        self.start()
        self.assertEqual(self.status()["abort_reason"], "NONE")

    def test_reconnect_observes_existing_experiment_without_restart(self) -> None:
        self.start()
        self.client.post(f"{_SESSION}/disconnect")
        self.clock.advance(300)
        active = self.client.post(f"{_SESSION}/connect").json()
        self.assertEqual(active["active_session_id"], 2)
        self.assertEqual(self.status(2)["elapsed_ms"], 300)
        stale_abort = self.client.post(f"{_MOTION}/abort", json={"session_id": 1})
        self.assertEqual(stale_abort.status_code, 409)
        self.client.post(f"{_SESSION}/disconnect")
        self.clock.advance(900)
        active = self.client.post(f"{_SESSION}/connect").json()
        self.assertEqual(active["active_session_id"], 3)
        completed = self.status(3)
        self.assertEqual(completed["state"], "COMPLETED")
        self.assertEqual(completed["elapsed_ms"], 1_000)

    def test_duration_limit_and_generic_command_policy(self) -> None:
        oversized = self.client.post(
            f"{_MOTION}/start",
            json={"session_id": 1, "config": {**_CONFIG, "excitation_ms": 10_000}},
        )
        self.assertEqual(oversized.status_code, 422)
        for command in ("START_MOTION_TEST", "ABORT_MOTION_TEST"):
            with self.subTest(command=command):
                response = self.client.post(
                    f"{_SESSION}/commands/execute", json={"session_id": 1, "command": command}
                )
                self.assertEqual(response.status_code, 403)
        response = self.client.post(
            f"{_SESSION}/commands/execute",
            json={"session_id": 1, "command": "GET_MOTION_TEST_STATUS"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["record_interpretations"][0]["status"], "DECODED")
        self.assertEqual(self.status()["state"], "IDLE")

    def test_opt_in_factory_and_default_demo_stay_distinct(self) -> None:
        self.start()
        with TestClient(create_tuning_demo_app()) as client:
            active = client.post(f"{_SESSION}/connect").json()
            commands = {entry["name"] for entry in active["command_registry"]["commands"]}
            self.assertIn("START_MOTION_TEST", commands)
            self.assertIn("ABORT_MOTION_TEST", commands)
            status = client.get(f"{_MOTION}/status", params={"session_id": 1}).json()["status"]
            self.assertEqual(status["state"], "IDLE")
        with TestClient(create_app()) as client:
            active = client.post(f"{_SESSION}/connect").json()
            commands = {entry["name"] for entry in active["command_registry"]["commands"]}
            self.assertNotIn("START_MOTION_TEST", commands)
            self.assertNotIn("ABORT_MOTION_TEST", commands)
            response = client.post(f"{_MOTION}/start", json={"session_id": 1, "config": _CONFIG})
            self.assertEqual(response.status_code, 409)


class MotionTestDemoDeviceTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_profiles_and_running_start_do_not_replace_experiment(self) -> None:
        clock = ManualClock()
        transport = TuningDemoDevice(clock_ns=clock).create_transport()
        await transport.open()
        self.addAsyncCleanup(transport.close)
        for command in (
            "START_MOTION_TEST",
            _START.replace("profile=STEP", "profile=RAMP"),
            _START + " velocity=0.2",
            _START + " unknown=1",
            _START.replace("excitation_ms=500", "excitation_ms=0"),
            _START.replace("excitation_ms=500", "excitation_ms=10001"),
            " ".join(
                "velocity=nan" if token.startswith("velocity=") else token
                for token in _START.split()
            ),
            _START.removesuffix(" recovery_ms=300"),
        ):
            with self.subTest(command=command):
                result = await transport.execute(command, timeout_s=1)
                self.assertFalse(result.terminal.ok)
                status = await transport.execute("GET_MOTION_TEST_STATUS", timeout_s=1)
                self.assertEqual(status.records, ("M,1,2,0,0,0,0,0,10000",))
        self.assertTrue((await transport.execute(_START, timeout_s=1)).terminal.ok)
        clock.advance(400)
        duplicate = await transport.execute(_START, timeout_s=1)
        self.assertEqual(duplicate.terminal.error_reason, "INVALID_STATE")
        status = await transport.execute("GET_MOTION_TEST_STATUS", timeout_s=1)
        self.assertEqual(status.records, ("M,1,2,2,1,0,400,1000,10000",))
        clock.advance(-100)
        status = await transport.execute("GET_MOTION_TEST_STATUS", timeout_s=1)
        self.assertEqual(status.records, ("M,1,2,0,3,3,400,1000,10000",))

    async def test_lost_start_ack_does_not_reset_device(self) -> None:
        clock = ManualClock()
        device = TuningDemoDevice(clock_ns=clock)
        slow = ReplayTransport(device.respond, latency_s=1)
        await slow.open()
        try:
            with self.assertRaises(TransportTimeoutError):
                await slow.execute(_START, timeout_s=0.05)
        finally:
            await slow.close()
        clock.advance(1_500)
        fresh = device.create_transport()
        await fresh.open()
        self.addAsyncCleanup(fresh.close)
        status = await fresh.execute("GET_MOTION_TEST_STATUS", timeout_s=1)
        self.assertEqual(status.records, ("M,1,2,0,2,0,1000,1000,10000",))
