"""Lifecycle workflow postconditions, exclusive admission and generation fencing."""

import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, call, patch

from tari_engineering.models.flight_recorder_lifecycle import (
    FlightRecorderAction,
    FlightRecorderActionOutcome,
    FlightRecorderActionResult,
)
from tari_engineering.models.session import SessionState
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry
from tari_engineering.services.flight_recorder import FlightRecorder
from tari_engineering.services.flight_recorder_lifecycle import FlightRecorderLifecycleService
from tari_engineering.services.session_manager import SessionManager, SessionOperationError
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportBusyError, TransportTimeoutError
from tari_engineering.transport.flight_demo import flight_demo_metadata
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse
from tari_engineering.transport.tuning_demo import TuningDemoDevice


def _transaction(command: str, *records: str, error: str | None = None) -> TransactionResponse:
    return TransactionResponse(records, TerminalResponse(command, len(records), error))


class FlightRecorderLifecycleServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.transport = AsyncMock(spec=Transport)
        self.registry = parse_record_schema_registry(flight_demo_metadata())
        self.service = FlightRecorderLifecycleService(self.transport, timeout_s=2.0)
        self.fence = Mock()

    async def _execute(self, action: FlightRecorderAction) -> FlightRecorderActionResult:
        return await self.service.execute(action, self.registry, before_readback=self.fence)

    async def test_snapshot_verifies_only_selected_buffer(self) -> None:
        for action, raw in (
            (FlightRecorderAction.SNAPSHOT_FAST, "R,1,1,20,3200,0,100,1300"),
            (FlightRecorderAction.SNAPSHOT_SLOW, "R,1,0,20,3200,1,100,1300"),
        ):
            with self.subTest(action=action):
                self.transport.reset_mock()
                self.fence.reset_mock()
                self.transport.execute.side_effect = [
                    _transaction(action.value),
                    _transaction("GET_FLIGHT_STATUS", raw),
                ]
                result = await self._execute(action)
                self.assertEqual(result.outcome, FlightRecorderActionOutcome.VERIFIED)
                self.assertIsNotNone(result.status)
                self.assertEqual(
                    self.transport.execute.await_args_list,
                    [
                        call(action.value, timeout_s=2.0),
                        call("GET_FLIGHT_STATUS", timeout_s=2.0),
                    ],
                )
                self.fence.assert_called_once_with()

    async def test_rearm_accepts_new_samples_in_readback(self) -> None:
        self.transport.execute.side_effect = [
            _transaction("REARM_FLIGHT"),
            _transaction("GET_FLIGHT_STATUS", "R,1,0,25,3200,0,5,1300"),
        ]
        result = await self._execute(FlightRecorderAction.REARM)
        self.assertEqual(result.outcome, FlightRecorderActionOutcome.VERIFIED)
        assert result.status is not None
        self.assertEqual(result.status.fast.sample_count, 25)

    async def test_mismatch_returns_observation_not_requested_state(self) -> None:
        self.transport.execute.side_effect = [
            _transaction("REARM_FLIGHT"),
            _transaction("GET_FLIGHT_STATUS", "R,1,1,25,3200,0,5,1300"),
        ]
        result = await self._execute(FlightRecorderAction.REARM)
        self.assertEqual(result.outcome, FlightRecorderActionOutcome.STATE_MISMATCH)
        assert result.status is not None
        self.assertTrue(result.status.fast.frozen)
        self.assertEqual(self.transport.execute.await_count, 2)

    async def test_unexpected_ack_records_never_report_success(self) -> None:
        self.transport.execute.return_value = _transaction("REARM_FLIGHT", "unexpected")
        result = await self._execute(FlightRecorderAction.REARM)
        self.assertEqual(result.outcome, FlightRecorderActionOutcome.COMMAND_UNCERTAIN)
        self.assertIsNone(result.status)
        self.transport.execute.assert_awaited_once()
        self.fence.assert_not_called()

    async def test_device_error_does_not_retry(self) -> None:
        self.transport.execute.return_value = _transaction("REARM_FLIGHT", error="INTERNAL_ERROR")
        result = await self._execute(FlightRecorderAction.REARM)
        self.assertEqual(result.outcome, FlightRecorderActionOutcome.DEVICE_ERROR)
        self.assertIsNone(result.status)
        self.assertIn("INTERNAL_ERROR", result.message)
        self.transport.execute.assert_awaited_once()

    async def test_local_readback_failure_is_distinct_from_rejected_action(self) -> None:
        for failure in (
            TransportBusyError("busy"),
            _transaction("GET_FLIGHT_STATUS", error="INTERNAL_ERROR"),
            _transaction("GET_FLIGHT_STATUS", "R,1,0,25,1,0,0,1"),
        ):
            with self.subTest(failure=failure):
                self.transport.reset_mock()
                self.transport.execute.side_effect = [_transaction("REARM_FLIGHT"), failure]
                result = await self._execute(FlightRecorderAction.REARM)
                self.assertEqual(result.outcome, FlightRecorderActionOutcome.READBACK_FAILED)
                self.assertIsNone(result.status)
                self.assertEqual(self.transport.execute.await_count, 2)

    async def test_action_timeout_is_never_retried(self) -> None:
        self.transport.execute.side_effect = TransportTimeoutError("lost terminal")
        with self.assertRaises(TransportTimeoutError):
            await self._execute(FlightRecorderAction.REARM)
        self.transport.execute.assert_awaited_once()
        self.fence.assert_not_called()

    async def test_missing_schema_prevents_action(self) -> None:
        metadata = [item for item in flight_demo_metadata() if ",R,1," not in item]
        with self.assertRaises(ProtocolError):
            await self.service.execute(
                FlightRecorderAction.REARM,
                parse_record_schema_registry(metadata),
                before_readback=self.fence,
            )
        self.transport.execute.assert_not_awaited()

    async def test_generation_fence_prevents_readback_after_revocation(self) -> None:
        self.transport.execute.return_value = _transaction("REARM_FLIGHT")
        self.fence.side_effect = SessionOperationError("revoked")
        with self.assertRaises(SessionOperationError):
            await self._execute(FlightRecorderAction.REARM)
        self.transport.execute.assert_awaited_once()


class FlightRecorderLifecycleSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)
        self.transport = TuningDemoDevice().create_transport()
        await self.manager.connect(self.transport)

    async def test_rearm_requires_confirmation_even_without_http(self) -> None:
        with patch.object(self.transport, "execute", wraps=self.transport.execute) as execute:
            for confirmation in (False, 1, "true"):
                with (
                    self.subTest(confirmation=confirmation),
                    self.assertRaises(SessionOperationError),
                ):
                    await self.manager.change_flight_recorder(
                        FlightRecorderAction.REARM, session_id=1, confirm_discard=confirmation
                    )
            execute.assert_not_awaited()

    async def test_exclusive_workflow_covers_action_and_readback(self) -> None:
        entered = asyncio.Event()
        release = asyncio.Event()
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_FLIGHT_STATUS":
                entered.set()
                await release.wait()
            return await original(command, timeout_s=timeout_s)

        with patch.object(self.transport, "execute", side_effect=execute) as mocked:
            task = asyncio.create_task(
                self.manager.change_flight_recorder(
                    FlightRecorderAction.SNAPSHOT_FAST, session_id=1
                )
            )
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.change_flight_recorder(
                        FlightRecorderAction.REARM, session_id=1, confirm_discard=True
                    )
                with self.assertRaises(SessionOperationError):
                    await self.manager.get_flight_recorder_status(session_id=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.execute_debug_command("GET_COMMANDS", session_id=1)
                self.assertEqual(
                    mocked.await_args_list,
                    [
                        call("SNAPSHOT_FAST", timeout_s=3.0),
                        call("GET_FLIGHT_STATUS", timeout_s=3.0),
                    ],
                )
            finally:
                release.set()
                result = await task
        self.assertEqual(result.outcome, FlightRecorderActionOutcome.VERIFIED)

    async def test_disconnect_after_action_ack_prevents_followup_io(self) -> None:
        entered = asyncio.Event()
        release = asyncio.Event()
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            response = await original(command, timeout_s=timeout_s)
            if command == "SNAPSHOT_FAST":
                entered.set()
                await release.wait()
            return response

        with patch.object(self.transport, "execute", side_effect=execute) as mocked:
            task = asyncio.create_task(
                self.manager.change_flight_recorder(
                    FlightRecorderAction.SNAPSHOT_FAST, session_id=1
                )
            )
            disconnect = None
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                disconnect = asyncio.create_task(self.manager.disconnect())
                await asyncio.sleep(0)
                self.assertEqual(self.manager.view.state, SessionState.DISCONNECTED)
            finally:
                release.set()
                with self.assertRaises(SessionOperationError):
                    await task
                if disconnect is not None:
                    await disconnect
            mocked.assert_awaited_once_with("SNAPSHOT_FAST", timeout_s=3.0)

    async def test_inflight_dump_prevents_lifecycle_action(self) -> None:
        entered = asyncio.Event()
        release = asyncio.Event()
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "DUMP_FAST":
                entered.set()
                await release.wait()
            return await original(command, timeout_s=timeout_s)

        with patch.object(self.transport, "execute", side_effect=execute) as mocked:
            task = asyncio.create_task(
                self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
            )
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.change_flight_recorder(
                        FlightRecorderAction.REARM, session_id=1, confirm_discard=True
                    )
                self.assertEqual(
                    mocked.await_args_list,
                    [
                        call("GET_FLIGHT_STATUS", timeout_s=3.0),
                        call("DUMP_FAST", timeout_s=60.0),
                    ],
                )
            finally:
                release.set()
                await task
