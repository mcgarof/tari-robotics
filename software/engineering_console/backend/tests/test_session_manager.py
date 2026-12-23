"""Integration tests for initial session discovery and transport ownership."""

import asyncio
import unittest
from unittest.mock import AsyncMock

from tari_engineering.models.control_parameters import ParameterUpdate, ParameterUpdateRequest
from tari_engineering.models.parameter_tuning import (
    ParameterReadbackComplete,
    ParameterReadbackFailed,
    ParameterWriteRejected,
    ParameterWriteUncertain,
    ReadbackFailureKind,
)
from tari_engineering.models.session import (
    Capability,
    CapabilityStatus,
    ParameterFreshness,
    RecoveryAction,
    SessionIssueKind,
    SessionStage,
    SessionState,
)
from tari_engineering.protocol.parameter_update import ParameterUpdateError
from tari_engineering.services.command_execution import CommandDeniedError
from tari_engineering.services.session_manager import SessionManager, SessionOperationError
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportConnectionError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse

IDENTITY = "FW_INFO,1,TARI,NUCLEO_G474RE,4.4b.5b.5,1,0"
COMMANDS = [
    "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_CAN_STATS,DIAGNOSTICS,READ_ONLY,NONE",
    "CMD,1,DUMP_FAST,FLIGHT_RECORDER,READ_ONLY,NONE",
    "CMD,1,DUMP_SLOW,FLIGHT_RECORDER,READ_ONLY,NONE",
    "CMD,1,EVENTS_ON,EVENTS,STATE_CHANGING,NONE",
    "CMD,1,EVENTS_OFF,EVENTS,STATE_CHANGING,NONE",
    "CMD,1,GET_PARAM_DESCRIPTORS,PARAMETERS,READ_ONLY,NONE",
    "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE",
    "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS",
]
DESCRIPTOR = "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-"
VALUES = "PARAMS maxTorque=7.000000"


def responses(commands: list[str] | None = None) -> dict[str, list[str]]:
    records = COMMANDS if commands is None else commands
    return {
        "GET_FIRMWARE_INFO": [IDENTITY, "OK GET_FIRMWARE_INFO 1"],
        "GET_COMMANDS": [*records, f"OK GET_COMMANDS {len(records)}"],
        "GET_PARAM_DESCRIPTORS": [DESCRIPTOR, "OK GET_PARAM_DESCRIPTORS 1"],
        "GET_PARAMS": [VALUES, "OK GET_PARAMS 1"],
    }


class RecordingReplay(ReplayTransport):
    def __init__(self, records: dict[str, list[str]], *, latency_s: float = 0.0) -> None:
        super().__init__(records, latency_s=latency_s)
        self.calls: list[str] = []

    async def open(self) -> None:
        self.calls.append("open")
        await super().open()

    async def close(self) -> None:
        self.calls.append("close")
        await super().close()

    async def execute(self, command: str, *, timeout_s: float) -> TransactionResponse:
        self.calls.append(command)
        return await super().execute(command, timeout_s=timeout_s)


class SessionManagerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)

    async def test_complete_discovery_is_read_only_and_ordered(self) -> None:
        transport = RecordingReplay(responses())
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.READY)
        self.assertEqual(view.parameter_freshness, ParameterFreshness.VALID)
        self.assertIsNotNone(view.current_parameter_values)
        assert view.active is not None
        self.assertEqual(view.active.session_id, 1)
        self.assertIsNotNone(view.active.parameter_values)
        for capability in Capability:
            if capability == Capability.RECORD_DECODING:
                self.assertEqual(
                    view.capability_state(capability).status, CapabilityStatus.UNSUPPORTED
                )
            else:
                self.assertTrue(view.is_capability_available(capability))
        self.assertEqual(
            transport.calls,
            ["open", "GET_FIRMWARE_INFO", "GET_COMMANDS", "GET_PARAM_DESCRIPTORS", "GET_PARAMS"],
        )

    async def test_unsupported_features_do_not_degrade_or_trigger_requests(self) -> None:
        transport = RecordingReplay(responses(COMMANDS[:3]))
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.READY)
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        self.assertEqual(
            view.capability_state(Capability.PARAMETER_READING).status,
            CapabilityStatus.UNSUPPORTED,
        )
        self.assertEqual(transport.calls, ["open", "GET_FIRMWARE_INFO", "GET_COMMANDS"])

    async def test_read_only_parameters_without_set_command(self) -> None:
        transport = RecordingReplay(responses(COMMANDS[:-1]))
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.READY)
        self.assertTrue(view.is_capability_available(Capability.PARAMETER_READING))
        self.assertEqual(
            view.capability_state(Capability.PARAMETER_TUNING).status,
            CapabilityStatus.UNSUPPORTED,
        )

    async def test_unexpected_command_signature_is_not_used(self) -> None:
        records = [
            record.replace("GET_PARAMS,PARAMETERS,READ_ONLY", "GET_PARAMS,PARAMETERS,DESTRUCTIVE")
            for record in COMMANDS
        ]
        transport = RecordingReplay(responses(records))
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.READY)
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_READING))
        self.assertNotIn("GET_PARAMS", transport.calls)
        self.assertNotIn("GET_PARAM_DESCRIPTORS", transport.calls)

    async def test_parameter_descriptor_error_degrades_without_reading_values(self) -> None:
        records = responses()
        records["GET_PARAM_DESCRIPTORS"] = ["ERROR GET_PARAM_DESCRIPTORS INTERNAL_ERROR 0"]
        transport = RecordingReplay(records)
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.DEGRADED)
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        issue = view.capability_state(Capability.PARAMETER_READING).issue
        assert issue is not None
        self.assertEqual(issue.stage, SessionStage.PARAMETER_DESCRIPTORS)
        self.assertEqual(issue.recovery, RecoveryAction.RETRY)
        self.assertNotIn("GET_PARAMS", transport.calls)
        self.assertNotIn("close", transport.calls)

    async def test_value_error_retains_valid_descriptors(self) -> None:
        records = responses()
        records["GET_PARAMS"] = ["ERROR GET_PARAMS INTERNAL_ERROR 0"]
        view = await self.manager.connect(RecordingReplay(records))
        self.assertEqual(view.state, SessionState.DEGRADED)
        self.assertEqual(view.parameter_freshness, ParameterFreshness.UNKNOWN)
        self.assertIsNone(view.current_parameter_values)
        assert view.active is not None
        self.assertIsNotNone(view.active.parameter_registry)
        self.assertIsNone(view.active.parameter_values)
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_TUNING))

    async def test_mismatched_names_degrade_after_valid_terminal(self) -> None:
        records = responses()
        records["GET_PARAMS"] = ["PARAMS other=1.000000", "OK GET_PARAMS 1"]
        view = await self.manager.connect(RecordingReplay(records))
        self.assertEqual(view.state, SessionState.DEGRADED)
        issue = view.capability_state(Capability.PARAMETER_READING).issue
        assert issue is not None
        self.assertEqual(issue.kind, SessionIssueKind.PROTOCOL_ERROR)

    async def test_timeout_invalidates_whole_session(self) -> None:
        self.manager = SessionManager(timeout_s=0.01)
        self.addAsyncCleanup(self.manager.disconnect)
        records = responses()
        records["GET_PARAMS"] = [VALUES]
        transport = RecordingReplay(records)
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.FAILED)
        self.assertIsNone(view.active)
        assert view.retained is not None
        self.assertIsNotNone(view.retained.parameter_registry)
        self.assertFalse(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        assert view.issue is not None
        self.assertEqual(view.issue.recovery, RecoveryAction.RECONNECT)
        self.assertEqual(transport.calls[-1], "close")

    async def test_incompatible_firmware_retains_identity_without_discovery(self) -> None:
        records = responses()
        records["GET_FIRMWARE_INFO"] = [
            IDENTITY.removesuffix("1,0") + "2,0",
            "OK GET_FIRMWARE_INFO 1",
        ]
        transport = RecordingReplay(records)
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.FAILED)
        assert view.retained is not None and view.retained.firmware_info is not None
        self.assertEqual(view.retained.firmware_info.protocol_major, 2)
        assert view.issue is not None
        self.assertEqual(view.issue.kind, SessionIssueKind.INCOMPATIBLE_FIRMWARE)
        self.assertEqual(transport.calls, ["open", "GET_FIRMWARE_INFO", "close"])

    async def test_failed_mandatory_discovery_stops_initialization(self) -> None:
        records = responses()
        records["GET_COMMANDS"] = ["ERROR GET_COMMANDS INTERNAL_ERROR 0"]
        transport = RecordingReplay(records)
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.FAILED)
        assert view.issue is not None
        self.assertEqual(view.issue.stage, SessionStage.COMMAND_DISCOVERY)
        self.assertEqual(transport.calls[-1], "close")
        self.assertNotIn("GET_PARAM_DESCRIPTORS", transport.calls)

    async def test_disconnect_and_reconnect_uses_fresh_generation(self) -> None:
        first = await self.manager.connect(RecordingReplay(responses()))
        offline = await self.manager.disconnect()
        self.assertEqual(offline.state, SessionState.DISCONNECTED)
        self.assertEqual(offline.retained, first.active)
        second = await self.manager.connect(RecordingReplay(responses(COMMANDS[:3])))
        assert second.active is not None
        self.assertEqual(second.active.session_id, 2)
        self.assertIsNone(second.retained)
        self.assertIsNone(second.active.parameter_registry)

    async def test_duplicate_connect_does_not_replace_owned_transport(self) -> None:
        await self.manager.connect(RecordingReplay(responses()))
        other = RecordingReplay(responses())
        with self.assertRaises(RuntimeError):
            await self.manager.connect(other)
        self.assertEqual(other.calls, [])

    async def test_open_failure_closes_and_publishes_issue(self) -> None:
        transport = AsyncMock(spec=Transport)
        transport.open.side_effect = TransportConnectionError("open failed")
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.FAILED)
        transport.execute.assert_not_awaited()
        transport.close.assert_awaited_once()

    async def test_close_failure_prevents_replacing_owned_transport(self) -> None:
        transport = RecordingReplay(responses())
        await self.manager.connect(transport)
        real_close = transport.close
        transport.close = AsyncMock(side_effect=TransportConnectionError("close failed"))
        view = await self.manager.disconnect()
        self.assertEqual(view.state, SessionState.FAILED)
        self.assertIsNone(view.active)
        with self.assertRaises(RuntimeError):
            await self.manager.connect(RecordingReplay(responses()))
        transport.close = real_close
        await self.manager.disconnect()
        self.assertEqual(self.manager.view.state, SessionState.DISCONNECTED)

    async def test_cancellation_publishes_inactive_view_and_closes(self) -> None:
        transport = AsyncMock(spec=Transport)
        started = asyncio.Event()

        async def open_pending() -> None:
            started.set()
            await asyncio.Future()

        transport.open.side_effect = open_pending
        task = asyncio.create_task(self.manager.connect(transport))
        await started.wait()
        self.assertEqual(self.manager.view.state, SessionState.INITIALIZING)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        self.assertIsNone(self.manager.view.active)
        transport.close.assert_awaited_once()

    async def test_disconnect_waits_for_current_initialization(self) -> None:
        transport = RecordingReplay(responses())
        real_open = transport.open
        opening = asyncio.Event()
        release = asyncio.Event()

        async def open_pending() -> None:
            opening.set()
            await release.wait()
            await real_open()

        transport.open = open_pending
        connecting = asyncio.create_task(self.manager.connect(transport))
        await opening.wait()
        disconnecting = asyncio.create_task(self.manager.disconnect())
        await asyncio.sleep(0)
        self.assertFalse(disconnecting.done())
        release.set()
        connected, offline = await asyncio.gather(connecting, disconnecting)
        self.assertEqual(connected.state, SessionState.READY)
        self.assertEqual(offline.state, SessionState.DISCONNECTED)
        self.assertEqual(offline.retained, connected.active)
        self.assertEqual(transport.calls[-1], "close")

    async def test_cancelled_close_retains_ownership_for_explicit_cleanup(self) -> None:
        transport = RecordingReplay(responses())
        await self.manager.connect(transport)
        real_close = transport.close
        closing = asyncio.Event()

        async def close_pending() -> None:
            closing.set()
            await asyncio.Future()

        transport.close = close_pending
        task = asyncio.create_task(self.manager.disconnect())
        await closing.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        with self.assertRaises(RuntimeError):
            await self.manager.connect(RecordingReplay(responses()))
        transport.close = real_close
        await self.manager.disconnect()
        self.assertEqual(self.manager.view.state, SessionState.DISCONNECTED)


CAN_RECORDS = [
    "C,1,100,1,0,0,0,1,0,0,0,0,0,0",
    "P,1,1,1,0,0,0,0,0,0,0,0,0",
    *(f"Q,1,{index},1,0,0,0,0,0" for index in range(5)),
    "OK GET_CAN_STATS 7",
]


class MutableReplay(RecordingReplay):
    """Test-only scripted device whose next response can change."""

    def change_response(self, command: str, records: list[str]) -> None:
        self._responses[command] = tuple(records)


class ParameterRetryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)

    async def degraded_transport(self, *, descriptors_fail: bool = False) -> MutableReplay:
        records = responses()
        records["GET_CAN_STATS"] = CAN_RECORDS
        failed = "GET_PARAM_DESCRIPTORS" if descriptors_fail else "GET_PARAMS"
        records[failed] = [f"ERROR {failed} INTERNAL_ERROR 0"]
        transport = MutableReplay(records)
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.DEGRADED)
        return transport

    async def test_retry_reuses_valid_descriptors_and_generation(self) -> None:
        transport = await self.degraded_transport()
        original = self.manager.view.active
        transport.change_response("GET_PARAMS", [VALUES, "OK GET_PARAMS 1"])
        view = await self.manager.retry_parameters()
        self.assertEqual(view.state, SessionState.READY)
        assert original is not None and view.active is not None
        self.assertEqual(view.active.session_id, original.session_id)
        self.assertIs(view.active.parameter_registry, original.parameter_registry)
        self.assertTrue(view.is_capability_available(Capability.PARAMETER_TUNING))
        self.assertEqual(transport.calls.count("GET_PARAM_DESCRIPTORS"), 1)
        self.assertEqual(transport.calls.count("GET_PARAMS"), 2)

    async def test_retry_reads_missing_descriptors_before_values(self) -> None:
        transport = await self.degraded_transport(descriptors_fail=True)
        transport.change_response(
            "GET_PARAM_DESCRIPTORS", [DESCRIPTOR, "OK GET_PARAM_DESCRIPTORS 1"]
        )
        view = await self.manager.retry_parameters()
        self.assertEqual(view.state, SessionState.READY)
        self.assertEqual(transport.calls[-2:], ["GET_PARAM_DESCRIPTORS", "GET_PARAMS"])

    async def test_repeated_application_error_keeps_session_degraded(self) -> None:
        transport = await self.degraded_transport()
        view = await self.manager.retry_parameters()
        self.assertEqual(view.state, SessionState.DEGRADED)
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        self.assertNotIn("close", transport.calls)
        issue = view.capability_state(Capability.PARAMETER_READING).issue
        assert issue is not None
        self.assertEqual(issue.recovery, RecoveryAction.RETRY)

    async def test_retry_fatal_timeout_closes_transport(self) -> None:
        transport = await self.degraded_transport()
        execute = transport.execute

        async def fail(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_PARAMS":
                raise TransportTimeoutError("timeout")
            return await execute(command, timeout_s=timeout_s)

        transport.execute = fail
        view = await self.manager.retry_parameters()
        self.assertEqual(view.state, SessionState.FAILED)
        self.assertIsNone(view.active)
        self.assertEqual(transport.calls[-1], "close")

    async def test_retry_queue_busy_is_recoverable(self) -> None:
        transport = await self.degraded_transport()
        transport.execute = AsyncMock(side_effect=TransportBusyError("queue full"))
        view = await self.manager.retry_parameters()
        self.assertEqual(view.state, SessionState.DEGRADED)
        self.assertNotIn("close", transport.calls)

    async def test_can_read_during_retry_and_duplicate_retry_rejected(self) -> None:
        transport = await self.degraded_transport()
        transport.change_response("GET_PARAMS", [VALUES, "OK GET_PARAMS 1"])
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_PARAMS":
                entered.set()
                await release.wait()
            return await execute(command, timeout_s=timeout_s)

        transport.execute = gated
        task = asyncio.create_task(self.manager.retry_parameters())
        await entered.wait()
        try:
            self.assertEqual(
                self.manager.view.capability_state(Capability.PARAMETER_READING).status,
                CapabilityStatus.INITIALIZING,
            )
            with self.assertRaises(SessionOperationError):
                await self.manager.retry_parameters()
            stats = await asyncio.wait_for(self.manager.get_can_stats(), timeout=1)
            self.assertEqual(stats.timestamp_us, 100)
            self.assertFalse(task.done())
        finally:
            release.set()
            view = await task
        self.assertEqual(view.state, SessionState.READY)

    async def test_fatal_can_error_fences_late_retry_result(self) -> None:
        transport = await self.degraded_transport()
        transport.change_response("GET_PARAMS", [VALUES, "OK GET_PARAMS 1"])
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()
        fatal_entered = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_PARAMS":
                # Hold a valid response after transport completion.
                result = await execute(command, timeout_s=timeout_s)
                entered.set()
                await release.wait()
                return result
            if command == "GET_CAN_STATS":
                fatal_entered.set()
                raise TransportTimeoutError("CAN timeout")
            return await execute(command, timeout_s=timeout_s)

        transport.execute = gated
        retry = asyncio.create_task(self.manager.retry_parameters())
        await entered.wait()
        can = asyncio.create_task(self.manager.get_can_stats())
        await fatal_entered.wait()
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        release.set()
        await retry
        with self.assertRaises(TransportTimeoutError):
            await can
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        assert self.manager.view.retained is not None
        self.assertIsNone(self.manager.view.retained.parameter_values)
        self.assertEqual(transport.calls[-1], "close")

    async def test_disconnect_drains_can_and_rejects_stale_result(self) -> None:
        transport = await self.degraded_transport()
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            result = await execute(command, timeout_s=timeout_s)
            entered.set()
            await release.wait()
            return result

        transport.execute = gated
        can = asyncio.create_task(self.manager.get_can_stats())
        await entered.wait()
        closing = asyncio.create_task(self.manager.disconnect())
        await asyncio.sleep(0)
        self.assertEqual(self.manager.view.state, SessionState.DISCONNECTED)
        self.assertFalse(closing.done())
        release.set()
        with self.assertRaises(SessionOperationError):
            await can
        await closing
        self.assertEqual(transport.calls[-1], "close")

    async def test_no_retry_or_diagnostics_while_disconnected(self) -> None:
        with self.assertRaises(SessionOperationError):
            await self.manager.retry_parameters()
        with self.assertRaises(SessionOperationError):
            await self.manager.get_can_stats()

    async def test_can_busy_does_not_invalidate_session(self) -> None:
        transport = await self.degraded_transport()
        transport.execute = AsyncMock(side_effect=TransportBusyError("queue full"))
        with self.assertRaises(TransportBusyError):
            await self.manager.get_can_stats()
        self.assertEqual(self.manager.view.state, SessionState.DEGRADED)

    async def test_cancelled_retry_invalidates_and_closes(self) -> None:
        transport = await self.degraded_transport()
        started = asyncio.Event()

        async def pending(command: str, *, timeout_s: float) -> TransactionResponse:
            started.set()
            await asyncio.Future()
            raise AssertionError("unreachable")

        transport.execute = pending
        task = asyncio.create_task(self.manager.retry_parameters())
        await started.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        self.assertEqual(transport.calls[-1], "close")

    async def test_retry_does_not_enable_unsupported_tuning(self) -> None:
        records = responses(COMMANDS[:-1])
        records["GET_PARAMS"] = ["ERROR GET_PARAMS INTERNAL_ERROR 0"]
        transport = MutableReplay(records)
        await self.manager.connect(transport)
        transport.change_response("GET_PARAMS", [VALUES, "OK GET_PARAMS 1"])
        view = await self.manager.retry_parameters()
        self.assertEqual(view.state, SessionState.READY)
        self.assertTrue(view.is_capability_available(Capability.PARAMETER_READING))
        self.assertEqual(
            view.capability_state(Capability.PARAMETER_TUNING).status,
            CapabilityStatus.UNSUPPORTED,
        )


class SessionHealthTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)

    async def wait_failed(self) -> None:
        async with asyncio.timeout(1):
            while self.manager.view.state != SessionState.FAILED:
                await asyncio.sleep(0)

    async def test_idle_failure_invalidates_and_retains_without_request(self) -> None:
        transport = RecordingReplay(responses())
        connected = await self.manager.connect(transport)
        monitor = self.manager._health_task
        assert monitor is not None
        requests = list(transport.calls)
        await transport.inject_failure()
        await asyncio.wait_for(monitor, timeout=1)
        view = self.manager.view
        self.assertEqual(view.state, SessionState.FAILED)
        self.assertEqual(view.retained, connected.active)
        self.assertIsNone(view.active)
        self.assertEqual(transport.calls, [*requests, "close"])
        self.assertFalse(view.is_capability_available(Capability.CAN_DIAGNOSTICS))

    async def test_normal_disconnect_stops_watcher_before_closing(self) -> None:
        transport = RecordingReplay(responses())
        connected = await self.manager.connect(transport)
        monitor = self.manager._health_task
        assert monitor is not None
        offline = await self.manager.disconnect()
        self.assertTrue(monitor.done())
        self.assertEqual(offline.state, SessionState.DISCONNECTED)
        self.assertEqual(offline.retained, connected.active)
        self.assertEqual(offline.parameter_freshness, ParameterFreshness.STALE)
        self.assertIsNone(offline.current_parameter_values)
        self.assertIsNotNone(offline.last_confirmed_parameter_values)
        second = await self.manager.connect(RecordingReplay(responses()))
        self.assertEqual(second.state, SessionState.READY)
        assert second.active is not None
        self.assertEqual(second.active.session_id, 2)

    async def test_failure_while_retry_result_pending_cannot_restore_ready(self) -> None:
        records = responses()
        records["GET_PARAMS"] = ["ERROR GET_PARAMS INTERNAL_ERROR 0"]
        transport = MutableReplay(records)
        await self.manager.connect(transport)
        monitor = self.manager._health_task
        assert monitor is not None
        transport.change_response("GET_PARAMS", [VALUES, "OK GET_PARAMS 1"])
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            result = await execute(command, timeout_s=timeout_s)
            if command == "GET_PARAMS":
                entered.set()
                await release.wait()
            return result

        transport.execute = gated
        retry = asyncio.create_task(self.manager.retry_parameters())
        await entered.wait()
        try:
            await transport.inject_failure()
            await self.wait_failed()
        finally:
            release.set()
            await retry
        await asyncio.wait_for(monitor, timeout=1)
        view = self.manager.view
        self.assertEqual(view.state, SessionState.FAILED)
        assert view.retained is not None
        self.assertIsNone(view.retained.parameter_values)
        self.assertEqual(transport.calls[-1], "close")

    async def test_failure_already_latched_before_monitor_starts(self) -> None:
        class FailAfterDiscovery(RecordingReplay):
            async def execute(self, command: str, *, timeout_s: float) -> TransactionResponse:
                result = await super().execute(command, timeout_s=timeout_s)
                if command == "GET_PARAMS":
                    await self.inject_failure()
                return result

        await self.manager.connect(FailAfterDiscovery(responses()))
        monitor = self.manager._health_task
        assert monitor is not None
        await asyncio.wait_for(monitor, timeout=1)
        self.assertEqual(self.manager.view.state, SessionState.FAILED)

    async def test_cross_loop_operation_is_rejected_before_mutating_session(self) -> None:
        transport = RecordingReplay(responses())
        connected = await self.manager.connect(transport)

        def disconnect_on_other_loop() -> None:
            asyncio.run(self.manager.disconnect())

        with self.assertRaisesRegex(SessionOperationError, "different event loop"):
            await asyncio.to_thread(disconnect_on_other_loop)
        self.assertIs(self.manager.view, connected)
        self.assertNotIn("close", transport.calls)

    async def test_superseding_disconnect_owns_close_failure(self) -> None:
        transport = RecordingReplay(responses())
        await self.manager.connect(transport)
        transport.execute = AsyncMock(side_effect=TransportTimeoutError("CAN timeout"))
        original_close = transport.close
        transport.close = AsyncMock(side_effect=TransportConnectionError("close failed"))
        try:
            # Queue disconnect ahead of fatal CAN cleanup while the lock is held.
            async with self.manager._lifecycle_lock:
                disconnect = asyncio.create_task(self.manager.disconnect())
                await asyncio.sleep(0)
                can = asyncio.create_task(self.manager.get_can_stats())
                await self.wait_failed()
            closed = await asyncio.wait_for(disconnect, timeout=1)
            with self.assertRaises(TransportTimeoutError):
                await asyncio.wait_for(can, timeout=1)
            self.assertIs(self.manager.view, closed)
            self.assertEqual(closed.state, SessionState.FAILED)
            assert closed.issue is not None
            self.assertEqual(closed.issue.message, "close failed")
            transport.close.assert_awaited_once()
        finally:
            transport.close = original_close


class GenericCommandSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)

    async def connect(self, *, degraded: bool = False) -> MutableReplay:
        records = responses()
        records["GET_CAN_STATS"] = CAN_RECORDS
        if degraded:
            records["GET_PARAMS"] = ["ERROR GET_PARAMS INTERNAL_ERROR 0"]
        transport = MutableReplay(records)
        await self.manager.connect(transport)
        return transport

    async def test_ready_command_uses_active_registry_and_preserves_view(self) -> None:
        transport = await self.connect()
        view = self.manager.view
        result = await self.manager.execute_debug_command("GET_PARAMS", session_id=1)
        self.assertTrue(result.terminal.ok)
        self.assertEqual(result.records, (VALUES,))
        self.assertIs(self.manager.view, view)
        self.assertEqual(transport.calls[-1], "GET_PARAMS")

    async def test_policy_denial_does_not_send_or_invalidate(self) -> None:
        transport = await self.connect()
        view = self.manager.view
        calls = list(transport.calls)
        for command in ("SET_PARAMS", "DUMP_FAST", "GET_PARAMS unexpected"):
            with self.subTest(command=command), self.assertRaises(CommandDeniedError):
                await self.manager.execute_debug_command(command, session_id=1)
        self.assertEqual(transport.calls, calls)
        self.assertIs(self.manager.view, view)

    async def test_disconnected_and_stale_session_id_never_send(self) -> None:
        with self.assertRaises(SessionOperationError):
            await self.manager.execute_debug_command("GET_PARAMS", session_id=1)
        old = await self.connect()
        await self.manager.disconnect()
        new = await self.connect()
        calls = list(new.calls)
        for session_id in (1, 0, -1):
            with self.subTest(session_id=session_id), self.assertRaises(SessionOperationError):
                await self.manager.execute_debug_command("GET_PARAMS", session_id=session_id)
        self.assertEqual(new.calls, calls)
        self.assertEqual(old.calls[-1], "close")
        result = await self.manager.execute_debug_command("GET_PARAMS", session_id=2)
        self.assertTrue(result.terminal.ok)

    async def test_initializing_session_rejects_even_with_discovered_registry(self) -> None:
        transport = MutableReplay(responses())
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_PARAMS":
                entered.set()
                await release.wait()
            return await execute(command, timeout_s=timeout_s)

        transport.execute = gated
        connecting = asyncio.create_task(self.manager.connect(transport))
        try:
            await asyncio.wait_for(entered.wait(), timeout=1)
            self.assertEqual(self.manager.view.state, SessionState.INITIALIZING)
            calls = list(transport.calls)
            with self.assertRaises(SessionOperationError):
                await self.manager.execute_debug_command("GET_COMMANDS", session_id=1)
            self.assertEqual(transport.calls, calls)
        finally:
            release.set()
            await connecting

    async def test_degraded_raw_reads_do_not_recover_capability(self) -> None:
        transport = await self.connect(degraded=True)
        view = self.manager.view
        error = await self.manager.execute_debug_command("GET_PARAMS", session_id=1)
        self.assertFalse(error.terminal.ok)
        transport.change_response("GET_PARAMS", [VALUES, "OK GET_PARAMS 1"])
        result = await self.manager.execute_debug_command("GET_PARAMS", session_id=1)
        self.assertTrue(result.terminal.ok)
        self.assertIs(self.manager.view, view)
        self.assertFalse(view.is_capability_available(Capability.PARAMETER_TUNING))
        self.assertEqual((await self.manager.retry_parameters()).state, SessionState.READY)

    async def test_busy_is_local_but_fatal_transport_error_closes(self) -> None:
        transport = await self.connect()
        transport.execute = AsyncMock(side_effect=TransportBusyError("queue full"))
        view = self.manager.view
        with self.assertRaises(TransportBusyError):
            await self.manager.execute_debug_command("GET_PARAMS", session_id=1)
        self.assertIs(self.manager.view, view)
        transport.execute = AsyncMock(side_effect=TransportTimeoutError("timeout"))
        with self.assertRaises(TransportTimeoutError):
            await self.manager.execute_debug_command("GET_PARAMS", session_id=1)
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        self.assertEqual(self.manager.view.retained, view.active)
        self.assertEqual(transport.calls[-1], "close")

    async def test_disconnect_drains_both_command_and_can_and_fences_results(self) -> None:
        transport = await self.connect()
        execute = transport.execute
        entered = {name: asyncio.Event() for name in ("GET_PARAMS", "GET_CAN_STATS")}
        release = {name: asyncio.Event() for name in entered}

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            result = await execute(command, timeout_s=timeout_s)
            entered[command].set()
            await release[command].wait()
            return result

        transport.execute = gated
        debug = asyncio.create_task(self.manager.execute_debug_command("GET_PARAMS", session_id=1))
        can = asyncio.create_task(self.manager.get_can_stats())
        closing = None
        try:
            for event in entered.values():
                await asyncio.wait_for(event.wait(), timeout=1)
            closing = asyncio.create_task(self.manager.disconnect())
            await asyncio.sleep(0)
            self.assertEqual(self.manager.view.state, SessionState.DISCONNECTED)
            self.assertFalse(closing.done())
            release["GET_PARAMS"].set()
            with self.assertRaises(SessionOperationError):
                await asyncio.wait_for(debug, timeout=1)
            self.assertFalse(closing.done())
            self.assertNotIn("close", transport.calls)
            release["GET_CAN_STATS"].set()
            with self.assertRaises(SessionOperationError):
                await asyncio.wait_for(can, timeout=1)
            await asyncio.wait_for(closing, timeout=1)
            self.assertEqual(transport.calls[-1], "close")
        finally:
            for event in release.values():
                event.set()
            await asyncio.gather(debug, can, return_exceptions=True)
            if closing is not None:
                await closing

    async def test_generic_command_can_run_during_parameter_retry(self) -> None:
        transport = await self.connect(degraded=True)
        transport.change_response("GET_PARAMS", [VALUES, "OK GET_PARAMS 1"])
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_PARAMS":
                entered.set()
                await release.wait()
            return await execute(command, timeout_s=timeout_s)

        transport.execute = gated
        retry = asyncio.create_task(self.manager.retry_parameters())
        try:
            await asyncio.wait_for(entered.wait(), timeout=1)
            result = await asyncio.wait_for(
                self.manager.execute_debug_command("GET_COMMANDS", session_id=1), timeout=1
            )
            self.assertTrue(result.terminal.ok)
            self.assertFalse(retry.done())
        finally:
            release.set()
            await retry
        self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_cancelled_generic_command_invalidates_and_drains(self) -> None:
        transport = await self.connect()
        started = asyncio.Event()

        async def pending(command: str, *, timeout_s: float) -> TransactionResponse:
            started.set()
            await asyncio.Future()
            raise AssertionError("unreachable")

        transport.execute = pending
        task = asyncio.create_task(self.manager.execute_debug_command("GET_PARAMS", session_id=1))
        await asyncio.wait_for(started.wait(), timeout=1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        self.assertEqual(transport.calls[-1], "close")


class ParameterTuningSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)
        self.request = ParameterUpdateRequest(
            updates=(ParameterUpdate(name="maxTorque", value=8.0),)
        )

    async def connect(self, *, write_supported: bool = True) -> MutableReplay:
        records = responses(COMMANDS if write_supported else COMMANDS[:-1])
        records["GET_CAN_STATS"] = CAN_RECORDS
        records["SET_PARAMS maxTorque=8"] = ["OK SET_PARAMS 0"]
        transport = MutableReplay(records)
        await self.manager.connect(transport)
        return transport

    async def test_success_uses_readback_and_preserves_generation(self) -> None:
        transport = await self.connect()
        transport.change_response("GET_PARAMS", ["PARAMS maxTorque=8.000000", "OK GET_PARAMS 1"])
        result = await self.manager.apply_parameters(self.request, session_id=1)
        self.assertIsInstance(result, ParameterReadbackComplete)
        view = self.manager.view
        self.assertEqual(view.parameter_freshness, ParameterFreshness.VALID)
        assert view.active is not None and view.current_parameter_values is not None
        self.assertEqual(view.active.session_id, 1)
        self.assertEqual(view.current_parameter_values.values[0].value, 8.0)
        self.assertEqual(transport.calls[-2:], ["SET_PARAMS maxTorque=8", "GET_PARAMS"])

    async def test_rejection_and_unsent_busy_preserve_confirmed_values(self) -> None:
        transport = await self.connect()
        old = self.manager.view.current_parameter_values
        transport.change_response("SET_PARAMS maxTorque=8", ["ERROR SET_PARAMS INVALID_STATE 0"])
        result = await self.manager.apply_parameters(self.request, session_id=1)
        self.assertIsInstance(result, ParameterWriteRejected)
        self.assertEqual(self.manager.view.current_parameter_values, old)
        self.assertEqual(transport.calls[-1], "SET_PARAMS maxTorque=8")

        transport.execute = AsyncMock(side_effect=TransportBusyError("queue full"))
        with self.assertRaises(TransportBusyError):
            await self.manager.apply_parameters(self.request, session_id=1)
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.VALID)
        self.assertEqual(self.manager.view.current_parameter_values, old)

    async def test_invalid_request_never_sends_and_keeps_freshness(self) -> None:
        transport = await self.connect()
        calls = list(transport.calls)
        request = ParameterUpdateRequest(updates=(ParameterUpdate(name="maxTorque", value=0.0),))
        with self.assertRaises(ParameterUpdateError):
            await self.manager.apply_parameters(request, session_id=1)
        self.assertEqual(transport.calls, calls)
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.VALID)

    async def test_unsupported_or_stale_session_cannot_write(self) -> None:
        transport = await self.connect(write_supported=False)
        calls = list(transport.calls)
        with self.assertRaises(SessionOperationError):
            await self.manager.apply_parameters(self.request, session_id=1)
        self.assertEqual(transport.calls, calls)
        await self.manager.disconnect()
        transport = await self.connect()
        calls = list(transport.calls)
        with self.assertRaises(SessionOperationError):
            await self.manager.apply_parameters(self.request, session_id=1)
        self.assertEqual(transport.calls, calls)

    async def test_readback_error_is_stale_and_retry_only_reads(self) -> None:
        transport = await self.connect()
        old = self.manager.view.current_parameter_values
        transport.change_response("GET_PARAMS", ["ERROR GET_PARAMS INTERNAL_ERROR 0"])
        result = await self.manager.apply_parameters(self.request, session_id=1)
        assert isinstance(result, ParameterReadbackFailed)
        self.assertEqual(result.kind, ReadbackFailureKind.DEVICE_ERROR)
        view = self.manager.view
        self.assertEqual(view.state, SessionState.DEGRADED)
        self.assertEqual(view.parameter_freshness, ParameterFreshness.STALE)
        self.assertIsNone(view.current_parameter_values)
        self.assertEqual(view.last_confirmed_parameter_values, old)
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        issue = view.capability_state(Capability.PARAMETER_READING).issue
        assert issue is not None
        self.assertEqual(issue.stage, SessionStage.PARAMETER_READBACK)
        with self.assertRaises(SessionOperationError):
            await self.manager.apply_parameters(self.request, session_id=1)
        transport.change_response("GET_PARAMS", ["PARAMS maxTorque=8.000000", "OK GET_PARAMS 1"])
        refreshed = await self.manager.retry_parameters()
        self.assertEqual(refreshed.parameter_freshness, ParameterFreshness.VALID)
        self.assertEqual(transport.calls.count("SET_PARAMS maxTorque=8"), 1)
        self.assertEqual(transport.calls[-1], "GET_PARAMS")

    async def test_uncertain_write_requires_reconciliation(self) -> None:
        transport = await self.connect()
        transport.change_response("SET_PARAMS maxTorque=8", ["ERROR SET_PARAMS INTERNAL_ERROR 0"])
        result = await self.manager.apply_parameters(self.request, session_id=1)
        self.assertIsInstance(result, ParameterWriteUncertain)
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.STALE)
        issue = self.manager.view.capability_state(Capability.PARAMETER_READING).issue
        assert issue is not None
        self.assertEqual(issue.stage, SessionStage.PARAMETER_WRITE)
        self.assertEqual(transport.calls[-1], "SET_PARAMS maxTorque=8")

    async def test_busy_readback_is_stale_not_valid(self) -> None:
        transport = await self.connect()
        execute = transport.execute

        async def busy(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_PARAMS":
                raise TransportBusyError("queue full")
            return await execute(command, timeout_s=timeout_s)

        transport.execute = busy
        result = await self.manager.apply_parameters(self.request, session_id=1)
        assert isinstance(result, ParameterReadbackFailed)
        self.assertEqual(result.kind, ReadbackFailureKind.BUSY)
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.STALE)

    async def test_fatal_readback_timeout_invalidates_and_retains_history(self) -> None:
        transport = await self.connect()
        old = self.manager.view.current_parameter_values
        execute = transport.execute

        async def fail(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_PARAMS":
                raise TransportTimeoutError("timeout")
            return await execute(command, timeout_s=timeout_s)

        transport.execute = fail
        with self.assertRaises(TransportTimeoutError):
            await self.manager.apply_parameters(self.request, session_id=1)
        view = self.manager.view
        self.assertEqual(view.state, SessionState.FAILED)
        self.assertEqual(view.parameter_freshness, ParameterFreshness.STALE)
        self.assertEqual(view.last_confirmed_parameter_values, old)
        assert view.issue is not None
        self.assertEqual(view.issue.stage, SessionStage.PARAMETER_READBACK)
        self.assertEqual(transport.calls[-1], "close")

    async def test_tuning_excludes_other_parameter_workflows_but_allows_diagnostics(self) -> None:
        transport = await self.connect()
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "SET_PARAMS maxTorque=8":
                entered.set()
                await release.wait()
            return await execute(command, timeout_s=timeout_s)

        transport.execute = gated
        task = asyncio.create_task(self.manager.apply_parameters(self.request, session_id=1))
        try:
            await asyncio.wait_for(entered.wait(), timeout=1)
            view = self.manager.view
            self.assertEqual(view.parameter_freshness, ParameterFreshness.UPDATING)
            self.assertIsNone(view.current_parameter_values)
            with self.assertRaises(SessionOperationError):
                await self.manager.apply_parameters(self.request, session_id=1)
            with self.assertRaises(SessionOperationError):
                await self.manager.retry_parameters()
            self.assertEqual((await self.manager.get_can_stats()).timestamp_us, 100)
            result = await self.manager.execute_debug_command("GET_COMMANDS", session_id=1)
            self.assertTrue(result.terminal.ok)
        finally:
            release.set()
            await task
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.VALID)

    async def test_fatal_can_during_write_prevents_readback_and_late_publication(self) -> None:
        transport = await self.connect()
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()
        can_failed = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "SET_PARAMS maxTorque=8":
                result = await execute(command, timeout_s=timeout_s)
                entered.set()
                await release.wait()
                return result
            if command == "GET_CAN_STATS":
                can_failed.set()
                raise TransportTimeoutError("CAN timeout")
            return await execute(command, timeout_s=timeout_s)

        transport.execute = gated
        count = transport.calls.count("GET_PARAMS")
        tuning = asyncio.create_task(self.manager.apply_parameters(self.request, session_id=1))
        can = None
        try:
            await asyncio.wait_for(entered.wait(), timeout=1)
            can = asyncio.create_task(self.manager.get_can_stats())
            await asyncio.wait_for(can_failed.wait(), timeout=1)
            self.assertEqual(self.manager.view.state, SessionState.FAILED)
        finally:
            release.set()
            with self.assertRaises(SessionOperationError):
                await asyncio.wait_for(tuning, timeout=1)
            if can is not None:
                with self.assertRaises(TransportTimeoutError):
                    await asyncio.wait_for(can, timeout=1)
        self.assertEqual(transport.calls.count("GET_PARAMS"), count)
        self.assertEqual(transport.calls[-1], "close")
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.STALE)

    async def test_disconnect_waits_for_tuning_and_retains_new_snapshot(self) -> None:
        transport = await self.connect()
        transport.change_response("GET_PARAMS", ["PARAMS maxTorque=8.000000", "OK GET_PARAMS 1"])
        execute = transport.execute
        entered = asyncio.Event()
        release = asyncio.Event()

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_PARAMS":
                entered.set()
                await release.wait()
            return await execute(command, timeout_s=timeout_s)

        transport.execute = gated
        tuning = asyncio.create_task(self.manager.apply_parameters(self.request, session_id=1))
        closing = None
        try:
            await asyncio.wait_for(entered.wait(), timeout=1)
            closing = asyncio.create_task(self.manager.disconnect())
            await asyncio.sleep(0)
            self.assertFalse(closing.done())
            self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.UPDATING)
            self.assertNotIn("close", transport.calls)
        finally:
            release.set()
            result = await asyncio.wait_for(tuning, timeout=1)
            self.assertIsInstance(result, ParameterReadbackComplete)
            if closing is not None:
                await asyncio.wait_for(closing, timeout=1)
        self.assertEqual(self.manager.view.state, SessionState.DISCONNECTED)
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.STALE)
        values = self.manager.view.last_confirmed_parameter_values
        assert values is not None
        self.assertEqual(values.values[0].value, 8.0)

    async def test_cancelled_write_invalidates_without_readback(self) -> None:
        transport = await self.connect()
        entered = asyncio.Event()

        async def pending(command: str, *, timeout_s: float) -> TransactionResponse:
            entered.set()
            await asyncio.Future()
            raise AssertionError("unreachable")

        transport.execute = pending
        task = asyncio.create_task(self.manager.apply_parameters(self.request, session_id=1))
        await asyncio.wait_for(entered.wait(), timeout=1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=1)
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        self.assertEqual(self.manager.view.parameter_freshness, ParameterFreshness.STALE)
        self.assertEqual(transport.calls[-1], "close")


SCHEMA_COMMAND = "CMD,1,GET_RECORD_SCHEMAS,SYSTEM,READ_ONLY,NONE"
SCHEMA_RESPONSE = [
    "SCHEMA,1,X,1,Example,1",
    "FIELD,1,X,1,0,value,UINT8,-",
    "OK GET_RECORD_SCHEMAS 2",
]


class RecordSchemaSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)

    def device(self, *, schemas_fail: bool = False, parameters_fail: bool = False) -> MutableReplay:
        records = responses([*COMMANDS, SCHEMA_COMMAND])
        records["GET_CAN_STATS"] = CAN_RECORDS
        records["GET_RECORD_SCHEMAS"] = (
            ["ERROR GET_RECORD_SCHEMAS INTERNAL_ERROR 0"] if schemas_fail else SCHEMA_RESPONSE
        )
        if parameters_fail:
            records["GET_PARAM_DESCRIPTORS"] = ["ERROR GET_PARAM_DESCRIPTORS INTERNAL_ERROR 0"]
        return MutableReplay(records)

    async def test_schema_discovery_is_connection_scoped(self) -> None:
        transport = self.device()
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.READY)
        self.assertTrue(view.is_capability_available(Capability.RECORD_DECODING))
        self.assertIsNotNone(view.current_record_schema_registry)
        self.assertEqual(transport.calls[-1], "GET_RECORD_SCHEMAS")
        offline = await self.manager.disconnect()
        self.assertIsNone(offline.current_record_schema_registry)
        assert offline.retained is not None
        self.assertIsNotNone(offline.retained.record_schema_registry)
        new = await self.manager.connect(RecordingReplay(responses()))
        self.assertEqual(new.state, SessionState.READY)
        self.assertEqual(
            new.capability_state(Capability.RECORD_DECODING).status, CapabilityStatus.UNSUPPORTED
        )
        self.assertIsNone(new.current_record_schema_registry)
        assert new.active is not None
        self.assertIsNone(new.active.record_schema_registry)

    async def test_optional_failure_preserves_raw_operations_and_manual_retry(self) -> None:
        transport = self.device(schemas_fail=True)
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.DEGRADED)
        self.assertTrue(view.is_capability_available(Capability.CAN_DIAGNOSTICS))
        self.assertTrue(view.is_capability_available(Capability.PARAMETER_READING))
        self.assertIsNone(view.current_record_schema_registry)
        issue = view.capability_state(Capability.RECORD_DECODING).issue
        assert issue is not None
        self.assertEqual(issue.stage, SessionStage.RECORD_SCHEMA_DISCOVERY)
        self.assertEqual(issue.recovery, RecoveryAction.RETRY)
        result = await self.manager.execute_debug_command("GET_CAN_STATS", session_id=1)
        self.assertTrue(result.terminal.ok)
        transport.change_response("GET_RECORD_SCHEMAS", SCHEMA_RESPONSE)
        recovered = await self.manager.retry_record_schemas()
        self.assertEqual(recovered.state, SessionState.READY)
        self.assertIsNotNone(recovered.current_record_schema_registry)
        self.assertEqual(recovered.current_parameter_values, view.current_parameter_values)
        with self.assertRaises(SessionOperationError):
            await self.manager.retry_record_schemas()

    async def test_malformed_schema_degrades_but_timeout_invalidates_connection(self) -> None:
        transport = self.device()
        transport.change_response(
            "GET_RECORD_SCHEMAS", ["SCHEMA,1,X,1,Example,1", "OK GET_RECORD_SCHEMAS 1"]
        )
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.DEGRADED)
        issue = view.capability_state(Capability.RECORD_DECODING).issue
        assert issue is not None
        self.assertEqual(issue.kind, SessionIssueKind.PROTOCOL_ERROR)
        transport.execute = AsyncMock(side_effect=TransportTimeoutError("timeout"))
        failed = await self.manager.retry_record_schemas()
        self.assertEqual(failed.state, SessionState.FAILED)
        self.assertIsNone(failed.current_record_schema_registry)

    async def test_invalid_signature_is_not_exercised(self) -> None:
        commands = [*COMMANDS, SCHEMA_COMMAND.replace("READ_ONLY", "STATE_CHANGING")]
        transport = RecordingReplay(responses(commands))
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.READY)
        self.assertEqual(
            view.capability_state(Capability.RECORD_DECODING).status, CapabilityStatus.UNSUPPORTED
        )
        self.assertNotIn("GET_RECORD_SCHEMAS", transport.calls)

    async def test_two_retries_preserve_each_others_snapshot_data(self) -> None:
        transport = self.device(schemas_fail=True, parameters_fail=True)
        view = await self.manager.connect(transport)
        self.assertEqual(view.state, SessionState.DEGRADED)
        transport.change_response("GET_RECORD_SCHEMAS", SCHEMA_RESPONSE)
        transport.change_response(
            "GET_PARAM_DESCRIPTORS", [DESCRIPTOR, "OK GET_PARAM_DESCRIPTORS 1"]
        )
        entered = asyncio.Event()
        release = asyncio.Event()
        execute = transport.execute

        async def gated(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_RECORD_SCHEMAS":
                entered.set()
                await release.wait()
            return await execute(command, timeout_s=timeout_s)

        transport.execute = gated
        schema_retry = asyncio.create_task(self.manager.retry_record_schemas())
        await entered.wait()
        parameter_retry = asyncio.create_task(self.manager.retry_parameters())
        await asyncio.sleep(0)
        try:
            with self.assertRaises(SessionOperationError):
                await self.manager.retry_record_schemas()
        finally:
            release.set()
            await asyncio.gather(schema_retry, parameter_retry)
        final = self.manager.view
        self.assertEqual(final.state, SessionState.READY)
        self.assertIsNotNone(final.current_record_schema_registry)
        self.assertIsNotNone(final.current_parameter_values)
