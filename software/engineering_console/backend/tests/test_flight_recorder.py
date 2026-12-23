"""Read-only flight recorder acquisition and session admission tests."""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from tari_engineering.models.control_parameters import ParameterUpdate, ParameterUpdateRequest
from tari_engineering.models.flight_recorder_lifecycle import FlightRecorderAction
from tari_engineering.models.record_schema import RecordSchemaRegistry
from tari_engineering.models.session import SessionState
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry
from tari_engineering.services.command_execution import CommandDeniedError
from tari_engineering.services.flight_recorder import FlightRecorder, FlightRecorderService
from tari_engineering.services.session_manager import SessionManager, SessionOperationError
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError, TransportTimeoutError
from tari_engineering.transport.flight_demo import flight_demo_metadata
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

_METADATA = (
    "SCHEMA,1,F,1,Fast,2",
    "FIELD,1,F,1,0,timestamp_us,UINT32,us",
    "FIELD,1,F,1,1,pitch,INT16,mrad",
    "ENUM_VALUE,1,F,1,1,-32768,INVALID",
    "SCHEMA,1,S,1,Slow,1",
    "FIELD,1,S,1,0,timestamp_us,UINT32,us",
    "SCHEMA,1,F,2,FastV2,1",
    "FIELD,1,F,2,0,timestamp_us,UINT32,us",
)
_COMMANDS = (
    "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_RECORD_SCHEMAS,SYSTEM,READ_ONLY,NONE",
    "CMD,1,DUMP_FAST,FLIGHT_RECORDER,READ_ONLY,NONE",
    "CMD,1,DUMP_SLOW,FLIGHT_RECORDER,READ_ONLY,NONE",
)


def _responses() -> dict[str, list[str]]:
    return {
        "GET_COMMANDS": [*_COMMANDS, f"OK GET_COMMANDS {len(_COMMANDS)}"],
        "GET_FIRMWARE_INFO": ["FW_INFO,1,TARI,NUCLEO_G474RE,test,1,0", "OK GET_FIRMWARE_INFO 1"],
        "GET_RECORD_SCHEMAS": [*_METADATA, f"OK GET_RECORD_SCHEMAS {len(_METADATA)}"],
        "DUMP_FAST": ["F,1,100,-32768", "F,1,1100,15", "OK DUMP_FAST 2"],
        "DUMP_SLOW": ["S,1,100", "OK DUMP_SLOW 1"],
    }


class FlightRecorderServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.registry: RecordSchemaRegistry = parse_record_schema_registry(_METADATA)
        self.transport = AsyncMock(spec=Transport)
        self.service = FlightRecorderService(self.transport)

    def _response(self, *records: str, command: str = "DUMP_FAST") -> None:
        self.transport.execute.return_value = TransactionResponse(
            records, TerminalResponse(command, len(records))
        )

    async def test_fast_preserves_order_raw_and_symbols(self) -> None:
        self._response("F,1,100,-32768", "F,1,1100,15")
        records = await self.service.read(FlightRecorder.FAST, self.registry)
        self.assertEqual([record.raw for record in records], ["F,1,100,-32768", "F,1,1100,15"])
        self.assertEqual(records[0].fields[1].symbolic_name, "INVALID")
        self.transport.execute.assert_awaited_once_with("DUMP_FAST", timeout_s=60.0)
        self.transport.open.assert_not_awaited()
        self.transport.close.assert_not_awaited()

    async def test_slow_and_configurable_timeout(self) -> None:
        self._response("S,1,100", command="DUMP_SLOW")
        service = FlightRecorderService(self.transport, timeout_s=30)
        self.assertEqual((await service.read(FlightRecorder.SLOW, self.registry))[0].raw, "S,1,100")
        self.transport.execute.assert_awaited_once_with("DUMP_SLOW", timeout_s=30)

    async def test_zero_records_is_valid(self) -> None:
        self._response()
        self.assertEqual(await self.service.read(FlightRecorder.FAST, self.registry), ())

    async def test_invalid_payload_rejected_atomically(self) -> None:
        for raw in ("S,1,100", "F,3,100", "F,1,100,32768", "F,1,100", "F,2,100"):
            with self.subTest(raw=raw):
                self._response("F,1,0,1", raw)
                with self.assertRaises(ProtocolError):
                    await self.service.read(FlightRecorder.FAST, self.registry)

    async def test_missing_schema_no_io(self) -> None:
        registry = parse_record_schema_registry(_METADATA[4:6])
        with self.assertRaises(ProtocolError):
            await self.service.read(FlightRecorder.FAST, registry)
        self.transport.execute.assert_not_awaited()

    async def test_device_error_does_not_publish_partial_data(self) -> None:
        response = TransactionResponse(
            ("F,1,100,1",), TerminalResponse("DUMP_FAST", 1, "INTERNAL_ERROR")
        )
        self.transport.execute.return_value = response
        with self.assertRaises(TransportCommandError) as context:
            await self.service.read(FlightRecorder.FAST, self.registry)
        self.assertIs(context.exception.response, response)
        self.transport.execute.assert_awaited_once()

    async def test_timeout_is_not_retried(self) -> None:
        self.transport.execute.side_effect = TransportTimeoutError("test timeout")
        with self.assertRaises(TransportTimeoutError):
            await self.service.read(FlightRecorder.FAST, self.registry)
        self.transport.execute.assert_awaited_once()

    async def test_full_fast_capacity_through_transport(self) -> None:
        raw = tuple(f"F,1,{i * 1000},1" for i in range(3200))
        transport = ReplayTransport({"DUMP_FAST": [*raw, "OK DUMP_FAST 3200"]})
        await transport.open()
        self.addAsyncCleanup(transport.close)
        records = await FlightRecorderService(transport).read(FlightRecorder.FAST, self.registry)
        self.assertEqual(len(records), 3200)
        self.assertEqual(records[-1].raw, raw[-1])


class _ControlledReplay(ReplayTransport):
    def __init__(self, blocked_command: str = "DUMP_FAST") -> None:
        super().__init__(_responses())
        self.blocked_command = blocked_command
        self.entered = asyncio.Event()
        self.release = asyncio.Event()
        self.calls: list[str] = []

    async def execute(self, command: str, *, timeout_s: float) -> TransactionResponse:
        self.calls.append(command)
        if command == self.blocked_command:
            self.entered.set()
            await self.release.wait()
        return await super().execute(command, timeout_s=timeout_s)


class FlightRecorderSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)

    async def test_session_bound_dump_and_console_policy_unchanged(self) -> None:
        await self.manager.connect(ReplayTransport(_responses()))
        with self.assertRaises(SessionOperationError):
            await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=2)
        with self.assertRaises(CommandDeniedError):
            await self.manager.execute_debug_command("DUMP_FAST", session_id=1)
        result = await self.manager.read_flight_recorder(FlightRecorder.SLOW, session_id=1)
        self.assertEqual(len(result.records), 1)
        self.assertIsNone(result.motion_capture)
        self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_missing_record_decoding_rejects_dump(self) -> None:
        responses = _responses()
        commands = [item for item in _COMMANDS if "GET_RECORD_SCHEMAS" not in item]
        responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
        await self.manager.connect(ReplayTransport(responses))
        with self.assertRaises(SessionOperationError):
            await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
        self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_long_dump_rejects_other_operations_without_queuing(self) -> None:
        transport = _ControlledReplay()
        await self.manager.connect(transport)
        task = asyncio.create_task(
            self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
        )
        try:
            await asyncio.wait_for(transport.entered.wait(), timeout=1)
            with self.assertRaises(SessionOperationError):
                await self.manager.execute_debug_command("GET_COMMANDS", session_id=1)
            with self.assertRaises(SessionOperationError):
                await self.manager.read_flight_recorder(FlightRecorder.SLOW, session_id=1)
            with self.assertRaises(SessionOperationError):
                await self.manager.retry_record_schemas(session_id=1)
            with self.assertRaises(SessionOperationError):
                await self.manager.retry_parameters(session_id=1)
            request = ParameterUpdateRequest(
                updates=(ParameterUpdate(name="maxTorque", value=5.0),)
            )
            with self.assertRaises(SessionOperationError):
                await self.manager.apply_parameters(request, session_id=1)
        finally:
            transport.release.set()
            result = await task
        self.assertEqual(len(result.records), 2)
        self.assertIsNone(result.motion_capture)
        self.assertEqual(transport.calls.count("GET_COMMANDS"), 1)
        self.assertNotIn("DUMP_SLOW", transport.calls)
        await self.manager.execute_debug_command("GET_COMMANDS", session_id=1)

    async def test_completed_device_error_is_local(self) -> None:
        responses = _responses()
        responses["DUMP_FAST"] = ["ERROR DUMP_FAST NOT_FROZEN 0"]
        await self.manager.connect(ReplayTransport(responses))
        with self.assertRaises(TransportCommandError):
            await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
        self.assertEqual(self.manager.view.state, SessionState.READY)
        await self.manager.read_flight_recorder(FlightRecorder.SLOW, session_id=1)

    async def test_dump_rejected_while_short_command_inflight(self) -> None:
        transport = _ControlledReplay()
        await self.manager.connect(transport)
        transport.blocked_command = "GET_COMMANDS"
        task = asyncio.create_task(self.manager.execute_debug_command("GET_COMMANDS", session_id=1))
        try:
            await asyncio.wait_for(transport.entered.wait(), timeout=1)
            with self.assertRaises(SessionOperationError):
                await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
        finally:
            transport.release.set()
            await task
        self.assertNotIn("DUMP_FAST", transport.calls)
        await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)

    async def test_transport_timeout_invalidates_session(self) -> None:
        responses = _responses()

        def respond(command: str) -> list[str]:
            if command == "DUMP_FAST":
                raise TransportTimeoutError("test timeout")
            return responses[command]

        await self.manager.connect(ReplayTransport(respond))
        with self.assertRaises(TransportTimeoutError):
            await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        await self.manager.disconnect()
        await self.manager.connect(ReplayTransport(_responses()))
        result = await self.manager.read_flight_recorder(FlightRecorder.SLOW, session_id=2)
        self.assertEqual(len(result.records), 1)


def _capture_responses(raw: str) -> dict[str, list[str]]:
    responses = _responses()
    commands = [
        *responses["GET_COMMANDS"][:-1],
        "CMD,1,GET_FLIGHT_STATUS,FLIGHT_RECORDER,READ_ONLY,NONE",
    ]
    metadata = [
        *responses["GET_RECORD_SCHEMAS"][:-1],
        *(item for item in flight_demo_metadata(capture_status=True) if ",R,2," in item),
    ]
    responses["GET_COMMANDS"] = [*commands, f"OK GET_COMMANDS {len(commands)}"]
    responses["GET_RECORD_SCHEMAS"] = [*metadata, f"OK GET_RECORD_SCHEMAS {len(metadata)}"]
    responses["GET_FLIGHT_STATUS"] = [raw, "OK GET_FLIGHT_STATUS 1"]
    return responses


_COMPLETED_CAPTURE = "R,2,1,2,3200,1,1,1300,0,1,2,0,100,100,1,0"


class FlightCaptureDownloadTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)

    async def test_reads_frozen_context_and_dump_in_order(self) -> None:
        transport = ReplayTransport(_capture_responses(_COMPLETED_CAPTURE))
        await self.manager.connect(transport)
        for recorder, count in ((FlightRecorder.FAST, 2), (FlightRecorder.SLOW, 1)):
            with self.subTest(recorder=recorder):
                with patch.object(transport, "execute", wraps=transport.execute) as execute:
                    result = await self.manager.read_flight_recorder(recorder, session_id=1)
                self.assertEqual(
                    [item.args[0] for item in execute.await_args_list],
                    ["GET_FLIGHT_STATUS", f"DUMP_{recorder.value}"],
                )
                self.assertEqual(len(result.records), count)
                self.assertIsNotNone(result.motion_capture)
                self.assertEqual(result.motion_capture.test_state, "COMPLETED")
                self.assertEqual(result.motion_capture.excitation_started_at_us, 0)

    async def test_unassociated_frozen_dump_has_no_test_context(self) -> None:
        transport = ReplayTransport(_capture_responses("R,2,1,2,3200,0,1,1300,0,0,0,0,0,0,0,0"))
        await self.manager.connect(transport)
        result = await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
        self.assertEqual(len(result.records), 2)
        self.assertIsNone(result.motion_capture)

    async def test_active_capture_or_live_selected_buffer_rejected_before_dump(self) -> None:
        for raw in (
            "R,2,1,2,3200,0,1,1300,1,0,0,0,0,0,0,0",
            "R,2,0,2,3200,1,1,1300,0,0,0,0,0,0,0,0",
        ):
            with self.subTest(raw=raw):
                transport = ReplayTransport(_capture_responses(raw))
                await self.manager.connect(transport)
                session_id = self.manager.view.active.session_id
                with patch.object(transport, "execute", wraps=transport.execute) as execute:
                    with self.assertRaises(SessionOperationError):
                        await self.manager.read_flight_recorder(
                            FlightRecorder.FAST, session_id=session_id
                        )
                    execute.assert_awaited_once_with("GET_FLIGHT_STATUS", timeout_s=3.0)
                self.assertEqual(self.manager.view.state, SessionState.READY)
                await self.manager.disconnect()

    async def test_count_mismatch_rejects_complete_result(self) -> None:
        transport = ReplayTransport(
            _capture_responses(_COMPLETED_CAPTURE.replace("1,2,3200", "1,3,3200"))
        )
        await self.manager.connect(transport)
        with patch.object(transport, "execute", wraps=transport.execute) as execute:
            with self.assertRaisesRegex(ProtocolError, "sample count"):
                await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
            self.assertEqual(execute.await_count, 2)
        self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_invalid_context_fails_without_falling_back_to_unlabeled_dump(self) -> None:
        transport = ReplayTransport(_capture_responses("R,2,1,2,3200"))
        await self.manager.connect(transport)
        with patch.object(transport, "execute", wraps=transport.execute) as execute:
            with self.assertRaises(ProtocolError):
                await self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
            execute.assert_awaited_once_with("GET_FLIGHT_STATUS", timeout_s=3.0)
        self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_exclusive_gate_covers_status_and_dump(self) -> None:
        transport = ReplayTransport(_capture_responses(_COMPLETED_CAPTURE))
        await self.manager.connect(transport)
        entered = asyncio.Event()
        release = asyncio.Event()
        original = transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_FLIGHT_STATUS":
                entered.set()
                await release.wait()
            return await original(command, timeout_s=timeout_s)

        with patch.object(transport, "execute", side_effect=execute) as mocked:
            task = asyncio.create_task(
                self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
            )
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.change_flight_recorder(
                        FlightRecorderAction.REARM, session_id=1, confirm_discard=True
                    )
                with self.assertRaises(SessionOperationError):
                    await self.manager.read_flight_recorder(FlightRecorder.SLOW, session_id=1)
                mocked.assert_awaited_once_with("GET_FLIGHT_STATUS", timeout_s=3.0)
            finally:
                release.set()
                result = await task
        self.assertIsNotNone(result.motion_capture)

    async def test_disconnect_during_status_does_not_send_dump(self) -> None:
        transport = ReplayTransport(_capture_responses(_COMPLETED_CAPTURE))
        await self.manager.connect(transport)
        entered = asyncio.Event()
        release = asyncio.Event()
        original = transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            result = await original(command, timeout_s=timeout_s)
            if command == "GET_FLIGHT_STATUS":
                entered.set()
                await release.wait()
            return result

        with patch.object(transport, "execute", side_effect=execute) as mocked:
            task = asyncio.create_task(
                self.manager.read_flight_recorder(FlightRecorder.FAST, session_id=1)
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
            mocked.assert_awaited_once_with("GET_FLIGHT_STATUS", timeout_s=3.0)
