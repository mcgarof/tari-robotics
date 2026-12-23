"""Semantic status interpretation and session-operation fencing."""

import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from pydantic import ValidationError

from tari_engineering.models.flight_recorder_status import FlightBufferStatus
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry
from tari_engineering.services.flight_recorder import FlightRecorder
from tari_engineering.services.flight_recorder_status import (
    FlightRecorderStatusService,
    has_flight_capture_status_schema,
)
from tari_engineering.services.session_manager import SessionManager, SessionOperationError
from tari_engineering.transport.base import Transport
from tari_engineering.transport.demo import create_demo_transport
from tari_engineering.transport.errors import TransportCommandError
from tari_engineering.transport.flight_demo import flight_demo_metadata
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

_COMMAND = "GET_FLIGHT_STATUS"
_RAW = "R,1,1,0,3200,0,100,1300"


class FlightRecorderStatusTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.registry = parse_record_schema_registry(flight_demo_metadata())
        self.transport = AsyncMock(spec=Transport)
        self.service = FlightRecorderStatusService(self.transport, timeout_s=2.5)

    def _response(self, *records: str, error: str | None = None) -> None:
        self.transport.execute.return_value = TransactionResponse(
            records, TerminalResponse(_COMMAND, len(records), error)
        )

    async def test_reads_mixed_buffer_states_once(self) -> None:
        self._response(_RAW)
        status = await self.service.read(self.registry)
        self.assertEqual(
            status.model_dump(),
            {
                "fast": {"frozen": True, "sample_count": 0, "capacity": 3200},
                "slow": {"frozen": False, "sample_count": 100, "capacity": 1300},
                "capture": None,
            },
        )
        self.transport.execute.assert_awaited_once_with(_COMMAND, timeout_s=2.5)
        self.transport.open.assert_not_awaited()
        self.transport.close.assert_not_awaited()

    async def test_capture_context_distinguishes_active_completed_and_aborted(self) -> None:
        registry = parse_record_schema_registry(flight_demo_metadata(capture_status=True))
        self.assertTrue(has_flight_capture_status_schema(registry))
        self.assertFalse(has_flight_capture_status_schema(self.registry))

        self._response("R,2,0,20,3200,0,5,1300,1,0,0,0,0,0,0,0")
        status = await self.service.read(registry)
        self.assertTrue(status.capture.active)
        self.assertFalse(status.capture.associated)
        self.assertIsNone(status.capture.excitation_started_at_us)

        # Timestamp zero is valid, including wrap of the device clock.
        self._response("R,2,1,20,3200,1,5,1300,0,1,2,0,100,100,1,0")
        status = await self.service.read(registry)
        self.assertTrue(status.capture.associated)
        self.assertEqual(status.capture.test_state, "COMPLETED")
        self.assertEqual(status.capture.excitation_started_at_us, 0)
        self.assertEqual(status.capture.duration_ms, 100)

        self._response("R,2,1,20,3200,1,5,1300,0,1,3,1,10,100,0,0")
        status = await self.service.read(registry)
        self.assertTrue(status.capture.associated)
        self.assertEqual(status.capture.test_state, "ABORTED")
        self.assertEqual(status.capture.abort_reason, "OPERATOR_REQUEST")
        self.assertIsNone(status.capture.excitation_started_at_us)

    async def test_capture_uses_discovered_field_order_and_enum_codes(self) -> None:
        metadata = [
            item.replace("R,2,12,capture_excitation_started,", "R,2,13,capture_excitation_started,")
            .replace(
                "R,2,13,capture_excitation_started_at_us,",
                "R,2,12,capture_excitation_started_at_us,",
            )
            .replace("ENUM_VALUE,1,R,2,8,2,COMPLETED", "ENUM_VALUE,1,R,2,8,9,COMPLETED")
            for item in flight_demo_metadata(capture_status=True)
        ]
        self._response("R,2,1,20,3200,1,5,1300,0,1,9,0,100,100,123456,1")
        status = await self.service.read(parse_record_schema_registry(metadata))
        self.assertEqual(status.capture.test_state, "COMPLETED")
        self.assertEqual(status.capture.excitation_started_at_us, 123456)

    async def test_invalid_capture_payload_is_rejected(self) -> None:
        registry = parse_record_schema_registry(flight_demo_metadata(capture_status=True))
        for raw in (
            "R,2,0,20,3200,1,5,1300,0,1,2,0,100,100,1,0",  # live FAST
            "R,2,1,20,3200,1,5,1300,1,1,2,0,100,100,1,0",  # active and associated
            "R,2,1,20,3200,1,5,1300,0,0,2,0,100,100,1,0",  # stale context
            "R,2,1,20,3200,1,5,1300,0,1,9,0,100,100,1,0",  # unknown state
            "R,2,1,20,3200,1,5,1300,0,1,1,0,50,100,1,0",  # nonterminal
            "R,2,1,20,3200,1,5,1300,0,1,2,0,50,100,1,0",  # incomplete COMPLETED
            "R,2,1,20,3200,1,5,1300,0,1,3,0,10,100,0,0",  # missing abort reason
            "R,2,1,20,3200,1,5,1300,0,1,3,1,10,100,0,5",  # absent but nonzero
            "R,2,1,20,3200,1,5,1300,0,1,2,0,0,0,0,0",  # zero duration
        ):
            with self.subTest(raw=raw):
                self._response(raw)
                with self.assertRaises(ProtocolError):
                    await self.service.read(registry)

    async def test_incompatible_capture_schema_prevents_io(self) -> None:
        for records in (
            [
                item.replace(
                    "capture_excitation_started_at_us,UINT32,us",
                    "capture_excitation_started_at_us,UINT32,ms",
                )
                for item in flight_demo_metadata(capture_status=True)
            ],
            [
                item.replace("ENUM_VALUE,1,R,2,8,2,COMPLETED", "ENUM_VALUE,1,R,2,8,2,FINISHED")
                for item in flight_demo_metadata(capture_status=True)
            ],
        ):
            with self.subTest(records=records):
                with self.assertRaises(ProtocolError):
                    await self.service.read(parse_record_schema_registry(records))
                self.transport.execute.assert_not_awaited()

    async def test_full_buffer_and_wire_bounds(self) -> None:
        self._response("R,1,0,4294967295,4294967295,1,1300,1300")
        status = await self.service.read(self.registry)
        self.assertEqual(status.fast.sample_count, 0xFFFFFFFF)
        self.assertEqual(status.slow.sample_count, status.slow.capacity)

    async def test_uses_discovered_order_not_hardcoded_offsets(self) -> None:
        metadata = [
            item.replace("R,1,1,fast_sample_count", "R,1,2,fast_sample_count").replace(
                "R,1,2,fast_capacity", "R,1,1,fast_capacity"
            )
            for item in flight_demo_metadata()
        ]
        self._response("R,1,1,3200,0,0,100,1300")
        status = await self.service.read(parse_record_schema_registry(metadata))
        self.assertEqual(status.fast.sample_count, 0)
        self.assertEqual(status.fast.capacity, 3200)

    async def test_invalid_payload_never_publishes_partial_status(self) -> None:
        for records in (
            (),
            (_RAW, _RAW),
            ("R,2,1,0,3200,0,100,1300",),
            ("S,1,100",),
            ("R,1,1,0,3200",),
            ("R,1,2,0,3200,0,100,1300",),
            ("R,1,1,3201,3200,0,100,1300",),
            ("R,1,1,0,0,0,100,1300",),
            ("R,1,1,-1,3200,0,100,1300",),
            ("R,1,1,0,4294967296,0,100,1300",),
        ):
            with self.subTest(records=records):
                self._response(*records)
                with self.assertRaises(ProtocolError):
                    await self.service.read(self.registry)

    async def test_incompatible_schema_prevents_io(self) -> None:
        metadata = flight_demo_metadata()
        for records in (
            [item for item in metadata if ",R,1," not in item],
            [
                item.replace("fast_capacity,UINT32,count", "fast_capacity,UINT16,count")
                for item in metadata
            ],
            [
                item.replace("slow_capacity,UINT32,count", "slow_capacity,UINT32,bytes")
                for item in metadata
            ],
            [item.replace("fast_frozen,BOOL,-", "fast_stopped,BOOL,-") for item in metadata],
        ):
            with self.subTest(records=records):
                with self.assertRaises(ProtocolError):
                    await self.service.read(parse_record_schema_registry(records))
                self.transport.execute.assert_not_awaited()

    async def test_device_error_rejects_even_valid_partial_record(self) -> None:
        self._response(_RAW, error="INTERNAL_ERROR")
        with self.assertRaises(TransportCommandError):
            await self.service.read(self.registry)
        self.transport.execute.assert_awaited_once()

    def test_model_rejects_coercion_and_invalid_occupancy(self) -> None:
        for values in (
            {"frozen": 1, "sample_count": 0, "capacity": 1},
            {"frozen": False, "sample_count": True, "capacity": 1},
            {"frozen": False, "sample_count": 2, "capacity": 1},
            {"frozen": False, "sample_count": 0, "capacity": 0},
        ):
            with self.subTest(values=values), self.assertRaises(ValidationError):
                FlightBufferStatus.model_validate(values)


class FlightRecorderStatusSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager()
        self.addAsyncCleanup(self.manager.disconnect)
        self.transport = create_demo_transport()
        await self.manager.connect(self.transport)

    async def test_long_dump_rejects_status_without_io(self) -> None:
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
                    await self.manager.get_flight_recorder_status(session_id=1)
                mocked.assert_awaited_once_with("DUMP_FAST", timeout_s=60.0)
            finally:
                release.set()
                await task
        status = await self.manager.get_flight_recorder_status(session_id=1)
        self.assertTrue(status.fast.frozen)
