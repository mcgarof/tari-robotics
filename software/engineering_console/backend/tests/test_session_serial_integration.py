"""Exercise the session stack over the real serial worker without hardware."""

import asyncio
import math
import struct
import threading
import time
import unittest

from tari_engineering.models.control_parameters import ParameterUpdate, ParameterUpdateRequest
from tari_engineering.models.parameter_tuning import (
    ParameterReadbackComplete,
    ParameterReadbackFailed,
    ParameterWriteRejected,
)
from tari_engineering.models.session import (
    Capability,
    ParameterFreshness,
    RecoveryAction,
    SessionState,
)
from tari_engineering.protocol.parameter_update import ParameterUpdateError
from tari_engineering.services.command_execution import CommandDeniedError
from tari_engineering.services.session_manager import SessionManager, SessionOperationError
from tari_engineering.transport.errors import TransportTimeoutError
from tari_engineering.transport.serial_config import SerialConfig
from tari_engineering.transport.serial_transport import SerialTransport

COMMANDS = [
    "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_CAN_STATS,DIAGNOSTICS,READ_ONLY,NONE",
    "CMD,1,GET_PARAM_DESCRIPTORS,PARAMETERS,READ_ONLY,NONE",
    "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE",
    "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS",
]
DISCOVERY = ["GET_FIRMWARE_INFO", "GET_COMMANDS", "GET_PARAM_DESCRIPTORS", "GET_PARAMS"]


class ScriptedPort:
    """Replace only the physical serial port; exchange framed bytes with the worker."""

    def __init__(self) -> None:
        self.timeout: float | None = None
        self.write_timeout: float | None = None
        self.failed = threading.Event()
        self.closed = threading.Event()
        self._lock = threading.Lock()
        self._rx = bytearray()
        self._commands: list[str] = []
        self._responses = {
            "GET_FIRMWARE_INFO": [
                "FW_INFO,1,TARI,NUCLEO_G474RE,4.4b.5b.5,1,0",
                "OK GET_FIRMWARE_INFO 1",
            ],
            "GET_COMMANDS": [*COMMANDS, f"OK GET_COMMANDS {len(COMMANDS)}"],
            "GET_PARAM_DESCRIPTORS": [
                "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-",
                "OK GET_PARAM_DESCRIPTORS 1",
            ],
            "GET_PARAMS": ["PARAMS maxTorque=7.000000", "OK GET_PARAMS 1"],
            "GET_CAN_STATS": [
                "C,1,100,1,0,0,0,1,0,0,0,0,0,0",
                "P,1,1,1,0,0,0,0,0,0,0,0,0",
                *(f"Q,1,{index},1,0,0,0,0,0" for index in range(5)),
                "OK GET_CAN_STATS 7",
            ],
        }

    def change_response(self, command: str, records: list[str]) -> None:
        with self._lock:
            self._responses[command] = records

    @property
    def commands(self) -> list[str]:
        with self._lock:
            return list(self._commands)

    @property
    def in_waiting(self) -> int:
        if self.failed.is_set():
            raise OSError("USB disconnected")
        with self._lock:
            return len(self._rx)

    def read(self, size: int = 1) -> bytes:
        with self._lock:
            # Exercise fragmented input instead of delivering complete records.
            count = min(size, 17)
            data = bytes(self._rx[:count])
            del self._rx[:count]
        if not data and self.timeout:
            time.sleep(min(self.timeout, 0.001))
        return data

    def _response_for(self, command: str) -> list[str]:
        """Resolve the response while the port lock is held."""
        return self._responses[command]

    def write(self, data: bytes) -> int:
        command = data.decode("ascii").strip()
        with self._lock:
            self._commands.append(command)
            records = self._response_for(command)
            if records:
                self._rx.extend(("\n".join(records) + "\n").encode("ascii"))
        return len(data)

    def close(self) -> None:
        self.closed.set()


class SessionSerialIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager(timeout_s=1)
        self.addAsyncCleanup(self.manager.disconnect)

    @staticmethod
    def transport(port: ScriptedPort) -> SerialTransport:
        return SerialTransport(
            SerialConfig(port="fake", worker_poll_interval_s=0.005),
            serial_factory=lambda config: port,
        )

    async def test_discovery_retry_and_can_over_serial_worker(self) -> None:
        port = ScriptedPort()
        port.change_response("GET_PARAMS", ["ERROR GET_PARAMS INTERNAL_ERROR 0"])
        degraded = await self.manager.connect(self.transport(port))
        self.assertEqual(degraded.state, SessionState.DEGRADED)
        self.assertEqual(port.commands, DISCOVERY)
        self.assertFalse(degraded.is_capability_available(Capability.PARAMETER_TUNING))
        self.assertEqual((await self.manager.get_can_stats()).timestamp_us, 100)

        port.change_response("GET_PARAMS", ["PARAMS maxTorque=7.000000", "OK GET_PARAMS 1"])
        ready = await self.manager.retry_parameters()
        self.assertEqual(ready.state, SessionState.READY)
        assert ready.active is not None and degraded.active is not None
        self.assertEqual(ready.active.session_id, degraded.active.session_id)
        self.assertTrue(ready.is_capability_available(Capability.PARAMETER_TUNING))
        self.assertEqual(port.commands, [*DISCOVERY, "GET_CAN_STATS", "GET_PARAMS"])
        offline = await self.manager.disconnect()
        self.assertEqual(offline.retained, ready.active)
        self.assertTrue(port.closed.is_set())

    async def test_full_event_dump_with_fragmented_reads_and_default_deadline(self) -> None:
        port = ScriptedPort()
        commands = [*COMMANDS, "CMD,1,DUMP_EVENTS,EVENTS,READ_ONLY,NONE"]
        port.change_response("GET_COMMANDS", [*commands, f"OK GET_COMMANDS {len(commands)}"])
        # Maximum-width wire values, including unknown ID and severity.
        records = [f"E,1,4294967295,{seq},65535,255" for seq in range(2**32 - 64, 2**32)]
        port.change_response("DUMP_EVENTS", [*records, "OK DUMP_EVENTS 64"])
        manager = SessionManager()
        self.addAsyncCleanup(manager.disconnect)
        ready = await manager.connect(self.transport(port))
        assert ready.active is not None
        result = await manager.execute_debug_command(
            "DUMP_EVENTS", session_id=ready.active.session_id
        )
        self.assertTrue(result.terminal.ok)
        self.assertEqual(result.records, tuple(records))
        self.assertEqual(port.commands, [*DISCOVERY, "DUMP_EVENTS"])

    async def test_idle_serial_failure_revokes_session_and_reconnects(self) -> None:
        port = ScriptedPort()
        ready = await self.manager.connect(self.transport(port))
        self.assertEqual(ready.state, SessionState.READY)
        monitor = self.manager._health_task
        assert monitor is not None

        port.failed.set()
        await asyncio.wait_for(asyncio.shield(monitor), timeout=2)
        failed = self.manager.view
        self.assertEqual(failed.state, SessionState.FAILED)
        self.assertEqual(failed.retained, ready.active)
        assert failed.issue is not None
        self.assertEqual(failed.issue.recovery, RecoveryAction.RECONNECT)
        self.assertTrue(port.closed.is_set())
        self.assertEqual(port.commands, DISCOVERY)
        with self.assertRaises(SessionOperationError):
            await self.manager.get_can_stats()

        replacement = ScriptedPort()
        new = await self.manager.connect(self.transport(replacement))
        self.assertEqual(new.state, SessionState.READY)
        assert new.active is not None and ready.active is not None
        self.assertEqual(new.active.session_id, ready.active.session_id + 1)
        self.assertEqual(replacement.commands, DISCOVERY)
        self.assertEqual(port.commands, DISCOVERY)

    async def test_generic_command_over_serial_worker(self) -> None:
        port = ScriptedPort()
        ready = await self.manager.connect(self.transport(port))
        assert ready.active is not None
        response = await self.manager.execute_debug_command(
            "GET_PARAMS", session_id=ready.active.session_id
        )
        self.assertTrue(response.terminal.ok)
        self.assertEqual(response.records, ("PARAMS maxTorque=7.000000",))
        self.assertIs(self.manager.view, ready)
        self.assertEqual(port.commands, [*DISCOVERY, "GET_PARAMS"])


class StatefulParameterDevice:
    """Small independent firmware test double, persistent across port instances."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._values = {"maxTorque": 5.0, "kpBalance": 1.0, "kdBalance": 0.5}
        self._idle = True
        self._fail_read = False
        self._drop_ack = False
        self._applied = 0

    @property
    def values(self) -> dict[str, float]:
        with self._lock:
            return dict(self._values)

    @property
    def applied(self) -> int:
        with self._lock:
            return self._applied

    def set_idle(self, idle: bool) -> None:
        with self._lock:
            self._idle = idle

    def fail_next_read(self) -> None:
        with self._lock:
            self._fail_read = True

    def drop_next_write_ack(self) -> None:
        with self._lock:
            self._drop_ack = True

    def respond(self, command: str) -> list[str] | None:
        with self._lock:
            if command == "GET_PARAM_DESCRIPTORS":
                return [
                    "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-",
                    "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0,NONE,-,NONE,-",
                    "PARAM_DESC,1,kdBalance,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-",
                    "OK GET_PARAM_DESCRIPTORS 3",
                ]
            if command == "GET_PARAMS":
                if self._fail_read:
                    self._fail_read = False
                    return ["ERROR GET_PARAMS INTERNAL_ERROR 0"]
                fields = " ".join(f"{name}={value:.6f}" for name, value in self._values.items())
                return [f"PARAMS {fields}", "OK GET_PARAMS 1"]
            if command.startswith("SET_PARAMS "):
                return self._apply(command)
            return None

    def _apply(self, command: str) -> list[str]:
        # Called under the device lock. Validate the entire candidate before commit.
        if not self._idle:
            return ["ERROR SET_PARAMS INVALID_STATE 0"]
        candidate = self._values.copy()
        seen: set[str] = set()
        try:
            for field in command.split(" ")[1:]:
                name, token = field.split("=")
                if name not in candidate or name in seen:
                    return ["ERROR SET_PARAMS INVALID_ARGUMENTS 0"]
                seen.add(name)
                value = struct.unpack("!f", struct.pack("!f", float(token)))[0]
                if not math.isfinite(value) or (name == "maxTorque" and value <= 0):
                    return ["ERROR SET_PARAMS INVALID_VALUE 0"]
                candidate[name] = value
        except (ValueError, OverflowError):
            return ["ERROR SET_PARAMS INVALID_ARGUMENTS 0"]

        self._values = candidate
        self._applied += 1
        if self._drop_ack:
            self._drop_ack = False
            return []
        return ["OK SET_PARAMS 0"]


class StatefulParameterPort(ScriptedPort):
    """Expose the same simulated device through a fresh byte transport."""

    def __init__(self, device: StatefulParameterDevice) -> None:
        super().__init__()
        self._device = device

    def _response_for(self, command: str) -> list[str]:
        response = self._device.respond(command)
        if response is not None:
            return response
        return super()._response_for(command)


class ParameterTuningSerialIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager(timeout_s=1)
        self.addAsyncCleanup(self.manager.disconnect)
        self.device = StatefulParameterDevice()
        self.port = StatefulParameterPort(self.device)
        await self.manager.connect(SessionSerialIntegrationTests.transport(self.port))
        self.assertEqual(self.manager.view.state, SessionState.READY)

    @staticmethod
    def request(*assignments: tuple[str, float]) -> ParameterUpdateRequest:
        return ParameterUpdateRequest(
            updates=tuple(ParameterUpdate(name=name, value=value) for name, value in assignments)
        )

    def assert_current_matches_device(self) -> None:
        values = self.manager.view.current_parameter_values
        assert values is not None
        self.assertEqual(
            {item.name: item.value for item in values.values},
            {name: float(f"{value:.6f}") for name, value in self.device.values.items()},
        )

    async def test_batch_and_partial_updates_reconcile_actual_device_state(self) -> None:
        request = self.request(("maxTorque", 6.25), ("kpBalance", 2.0))
        result = await self.manager.apply_parameters(request, session_id=1)
        self.assertIsInstance(result, ParameterReadbackComplete)
        self.assertEqual(
            self.device.values, {"maxTorque": 6.25, "kpBalance": 2.0, "kdBalance": 0.5}
        )
        self.assert_current_matches_device()
        self.assertEqual(
            self.port.commands,
            [*DISCOVERY, "SET_PARAMS maxTorque=6.25 kpBalance=2", "GET_PARAMS"],
        )
        self.assertIsInstance(
            await self.manager.apply_parameters(self.request(("kdBalance", -0.75)), session_id=1),
            ParameterReadbackComplete,
        )
        self.assertEqual(
            self.device.values, {"maxTorque": 6.25, "kpBalance": 2.0, "kdBalance": -0.75}
        )
        self.assert_current_matches_device()
        self.assertEqual(self.device.applied, 2)

    async def test_non_idle_rejection_does_not_change_device_or_snapshot(self) -> None:
        self.device.set_idle(False)
        old = self.device.values
        result = await self.manager.apply_parameters(
            self.request(("maxTorque", 6.25), ("kpBalance", 2.0)), session_id=1
        )
        self.assertIsInstance(result, ParameterWriteRejected)
        self.assertEqual(self.device.values, old)
        self.assertEqual(self.device.applied, 0)
        self.assertEqual(self.port.commands[-1], "SET_PARAMS maxTorque=6.25 kpBalance=2")
        self.assert_current_matches_device()
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.VALID)

    async def test_applied_write_and_failed_readback_reconcile_without_rewrite(self) -> None:
        old = self.manager.view.current_parameter_values
        self.device.fail_next_read()
        result = await self.manager.apply_parameters(
            self.request(("maxTorque", 6.25)), session_id=1
        )
        self.assertIsInstance(result, ParameterReadbackFailed)
        self.assertEqual(self.device.values["maxTorque"], 6.25)
        self.assertEqual(self.device.applied, 1)
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.STALE)
        self.assertEqual(self.manager.view.last_confirmed_parameter_values, old)
        self.assertIsNone(self.manager.view.current_parameter_values)
        with self.assertRaises(SessionOperationError):
            await self.manager.apply_parameters(self.request(("maxTorque", 7.0)), session_id=1)
        self.assertEqual((await self.manager.get_can_stats()).timestamp_us, 100)
        refreshed = await self.manager.retry_parameters()
        self.assertEqual(refreshed.parameter_freshness, ParameterFreshness.VALID)
        self.assert_current_matches_device()
        self.assertEqual(self.device.applied, 1)
        self.assertEqual(self.port.commands.count("SET_PARAMS maxTorque=6.25"), 1)
        self.assertEqual(self.port.commands[-2:], ["GET_CAN_STATS", "GET_PARAMS"])

    async def test_lost_ack_after_commit_requires_new_session_without_rewrite(self) -> None:
        historical = self.manager.view.current_parameter_values
        self.device.drop_next_write_ack()
        monitor = self.manager._health_task
        assert monitor is not None
        with self.assertRaises(TransportTimeoutError):
            await self.manager.apply_parameters(self.request(("maxTorque", 6.25)), session_id=1)
        view = self.manager.view
        self.assertEqual(view.state, SessionState.FAILED)
        self.assertEqual(view.parameter_freshness, ParameterFreshness.STALE)
        self.assertEqual(view.last_confirmed_parameter_values, historical)
        self.assertEqual(self.device.values["maxTorque"], 6.25)
        self.assertEqual(self.device.applied, 1)
        self.assertEqual(self.port.commands, [*DISCOVERY, "SET_PARAMS maxTorque=6.25"])
        # Wait for either caller-owned or monitor-owned cleanup to complete.
        await asyncio.wait_for(asyncio.gather(monitor, return_exceptions=True), timeout=2)
        # A fresh simulated byte channel has no leftover responses. A physical
        # serial reconnect would require externally established resynchronization.
        self.assertTrue(self.port.closed.is_set())
        replacement = StatefulParameterPort(self.device)
        reconnected = await self.manager.connect(
            SessionSerialIntegrationTests.transport(replacement)
        )
        self.assertEqual(reconnected.state, SessionState.READY)
        assert reconnected.active is not None
        self.assertEqual(reconnected.active.session_id, 2)
        self.assert_current_matches_device()
        self.assertEqual(self.device.applied, 1)
        self.assertEqual(replacement.commands, DISCOVERY)

    async def test_generic_console_cannot_mutate_stateful_device(self) -> None:
        old = self.device.values
        for command in ("SET_PARAMS", "SET_PARAMS maxTorque=6.25"):
            with self.subTest(command=command), self.assertRaises(CommandDeniedError):
                await self.manager.execute_debug_command(command, session_id=1)
        self.assertEqual(self.device.values, old)
        self.assertEqual(self.device.applied, 0)
        self.assertEqual(self.port.commands, DISCOVERY)

    async def test_invalid_batch_is_not_partially_submitted(self) -> None:
        old = self.device.values
        with self.assertRaises(ParameterUpdateError):
            await self.manager.apply_parameters(
                self.request(("kpBalance", 2.0), ("maxTorque", 0.0)), session_id=1
            )
        self.assertEqual(self.device.values, old)
        self.assertEqual(self.device.applied, 0)
        self.assertEqual(self.port.commands, DISCOVERY)
        self.assert_current_matches_device()
