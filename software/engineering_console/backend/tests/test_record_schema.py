"""Tests for schema discovery and schema-driven decoding."""

import unittest
from unittest.mock import AsyncMock

from pydantic import ValidationError

from tari_engineering.models.record_schema import WireType
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_decoder import decode_record
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry
from tari_engineering.services.record_schema_discovery import RecordSchemaDiscoveryService
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import TransportCommandError, TransportCommunicationError
from tari_engineering.transport.replay import ReplayTransport

# Independent fixture for the current firmware contract.
RECORDS = (
    "SCHEMA,1,C,1,CanDriverStats,12",
    "FIELD,1,C,1,0,timestamp_us,UINT32,us",
    "FIELD,1,C,1,1,tx_queued_count,UINT32,count",
    "FIELD,1,C,1,2,tx_queue_full_count,UINT32,count",
    "FIELD,1,C,1,3,tx_invalid_frame_count,UINT32,count",
    "FIELD,1,C,1,4,tx_enqueue_error_count,UINT32,count",
    "FIELD,1,C,1,5,rx_frame_count,UINT32,count",
    "FIELD,1,C,1,6,rx_rejected_frame_count,UINT32,count",
    "FIELD,1,C,1,7,rx_read_error_count,UINT32,count",
    "FIELD,1,C,1,8,rx_fifo_full_events,UINT32,count",
    "FIELD,1,C,1,9,rx_fifo_lost_events,UINT32,count",
    "FIELD,1,C,1,10,rx_fifo_high_watermark,UINT32,count",
    "FIELD,1,C,1,11,last_rx_id,UINT32,-",
    "SCHEMA,1,P,1,CanControllerStatus,11",
    "FIELD,1,P,1,0,error_counters_valid,BOOL,-",
    "FIELD,1,P,1,1,protocol_status_valid,BOOL,-",
    "FIELD,1,P,1,2,tec,UINT8,count",
    "FIELD,1,P,1,3,rec,UINT8,count",
    "FIELD,1,P,1,4,cel,UINT8,count",
    "FIELD,1,P,1,5,lec,UINT8,-",
    "FIELD,1,P,1,6,activity,UINT8,-",
    "FIELD,1,P,1,7,rx_error_passive,BOOL,-",
    "FIELD,1,P,1,8,error_passive,BOOL,-",
    "FIELD,1,P,1,9,warning,BOOL,-",
    "FIELD,1,P,1,10,bus_off,BOOL,-",
    "SCHEMA,1,Q,1,CanRequestStats,7",
    "FIELD,1,Q,1,0,request_id,UINT8,-",
    "ENUM_VALUE,1,Q,1,0,0,LEFT_ENCODER",
    "ENUM_VALUE,1,Q,1,0,1,RIGHT_ENCODER",
    "ENUM_VALUE,1,Q,1,0,2,LEFT_IQ",
    "ENUM_VALUE,1,Q,1,0,3,RIGHT_IQ",
    "ENUM_VALUE,1,Q,1,0,4,BUS_VOLTAGE",
    "FIELD,1,Q,1,1,requests_queued,UINT32,count",
    "FIELD,1,Q,1,2,send_failures,UINT32,count",
    "FIELD,1,Q,1,3,retry_attempts,UINT32,count",
    "FIELD,1,Q,1,4,retry_successes,UINT32,count",
    "FIELD,1,Q,1,5,dropped_requests,UINT32,count",
    "FIELD,1,Q,1,6,skipped_slots,UINT32,count",
)

COMMAND = "GET_RECORD_SCHEMAS"
SMALL = (
    "SCHEMA,1,X,1,Example,2",
    "FIELD,1,X,1,0,mode,UINT8,-",
    "ENUM_VALUE,1,X,1,0,2,ACTIVE",
    "FIELD,1,X,1,1,delta,INT32,count",
)


class RecordSchemaParserTests(unittest.TestCase):
    def test_current_firmware_registry(self) -> None:
        registry = parse_record_schema_registry(RECORDS)
        self.assertEqual(len(RECORDS), 38)
        self.assertEqual(len(registry.schemas), 3)
        schema = registry.find("Q", 1)
        assert schema is not None
        self.assertEqual(len(schema.fields), 7)
        self.assertEqual(schema.fields[0].wire_type, WireType.UINT8)
        self.assertEqual(
            [(entry.value, entry.name) for entry in schema.fields[0].enum_values],
            [
                (0, "LEFT_ENCODER"),
                (1, "RIGHT_ENCODER"),
                (2, "LEFT_IQ"),
                (3, "RIGHT_IQ"),
                (4, "BUS_VOLTAGE"),
            ],
        )

    def test_order_and_schema_version_are_independent(self) -> None:
        registry = parse_record_schema_registry(
            [*reversed(SMALL), "SCHEMA,1,X,2,ExampleV2,1", "FIELD,1,X,2,0,ready,BOOL,-"]
        )
        self.assertEqual(len(registry.schemas), 2)
        schema = registry.find("X", 1)
        assert schema is not None
        self.assertEqual([field.index for field in schema.fields], [0, 1])
        self.assertIsNotNone(registry.find("X", 2))

    def test_invalid_or_incomplete_registries(self) -> None:
        for records in (
            [],
            SMALL[:1],
            SMALL[1:],
            [*SMALL, SMALL[0]],
            [*SMALL, SMALL[1]],
            [*SMALL, SMALL[2]],
            [*SMALL, "ENUM_VALUE,1,X,1,0,3,ACTIVE"],
            [*SMALL, "ENUM_VALUE,1,X,1,0,256,INVALID"],
            [*SMALL, "ENUM_VALUE,1,X,1,2,0,ORPHAN"],
            [*SMALL, "FIELD,1,Y,1,0,extra,UINT8,-"],
            [*SMALL[:3], "FIELD,1,X,1,2,delta,INT32,count"],
            [*SMALL[:3], "FIELD,1,X,1,1,mode,INT32,count"],
            [*SMALL[:3], "FIELD,1,X,1,1,delta,FLOAT32,count"],
            [*SMALL[:3], "FIELD,1,X,1,1,delta,INT32,"],
            [*SMALL[:3], "FIELD,1,X,1,1,delta,INT32,café"],
            ["SCHEMA,2,X,1,Example,2", *SMALL[1:]],
            ["SCHEMA,1,X,1,Example,4294967295", *SMALL[1:]],
            ["SCHEMA,1,X,0,Example,2", *SMALL[1:]],
            [
                "SCHEMA,1,X,1,Example,1",
                "FIELD,1,X,1,0,m,BOOL,-",
                "ENUM_VALUE,1,X,1,0,1,TRUE",
            ],
        ):
            with self.subTest(records=records), self.assertRaises(ProtocolError):
                parse_record_schema_registry(records)

    def test_models_are_frozen(self) -> None:
        registry = parse_record_schema_registry(SMALL)
        with self.assertRaises(ValidationError):
            registry.schemas[0].fields[0].name = "changed"


class RecordDecoderTests(unittest.TestCase):
    def test_can_data_without_hardcoded_decoder(self) -> None:
        registry = parse_record_schema_registry(RECORDS)
        c = decode_record("C,1,100,1,0,0,0,1,0,0,0,0,0,0", registry)
        assert c is not None
        self.assertEqual(c.fields[0].name, "timestamp_us")
        self.assertEqual(c.fields[0].value, 100)
        self.assertEqual(c.fields[0].unit, "us")
        q = decode_record("Q,1,2,100,10,8,6,4,2", registry)
        assert q is not None
        self.assertEqual(q.fields[0].symbolic_name, "LEFT_IQ")
        self.assertEqual(q.fields[0].value, 2)
        self.assertEqual(q.fields[1].value, 100)
        self.assertEqual(q.raw, "Q,1,2,100,10,8,6,4,2")
        p = decode_record("P,1,1,0,130,12,5,3,8,0,1,1,0", registry)
        assert p is not None
        self.assertIs(p.fields[0].value, True)
        self.assertIs(p.fields[1].value, False)

    def test_unknown_mapping_and_schema_are_not_fabricated(self) -> None:
        registry = parse_record_schema_registry(SMALL)
        record = decode_record("X,1,42,-2147483648", registry)
        assert record is not None
        self.assertEqual(record.fields[0].value, 42)
        self.assertIsNone(record.fields[0].symbolic_name)
        self.assertIsNone(decode_record("X,2,42", registry))
        self.assertIsNone(decode_record("PARAMS kpBalance=0.0", registry))

    def test_malformed_known_records_are_errors(self) -> None:
        registry = parse_record_schema_registry(SMALL)
        for record in (
            "X",
            "X,bad,2,0",
            "X,1,2",
            "X,1,2,0,0",
            "X,1,256,0",
            "X,1,-1,0",
            "X,1,2,-2147483649",
            "X,1,2,2147483648",
            "X,1,+2,0",
            "X,1, 2,0",
            "X,1,٢,0",
        ):
            with self.subTest(record=record), self.assertRaises(ProtocolError):
                decode_record(record, registry)

    def test_all_supported_numeric_bounds(self) -> None:
        registry = parse_record_schema_registry(
            [
                "SCHEMA,1,B,1,Bounds,3",
                "FIELD,1,B,1,0,u16,UINT16,-",
                "FIELD,1,B,1,1,u32,UINT32,-",
                "FIELD,1,B,1,2,b,BOOL,-",
            ]
        )
        result = decode_record("B,1,65535,4294967295,1", registry)
        assert result is not None
        self.assertEqual([field.value for field in result.fields], [65535, 4294967295, True])
        for record in ("B,1,65536,0,1", "B,1,0,4294967296,1", "B,1,0,0,2"):
            with self.subTest(record=record), self.assertRaises(ProtocolError):
                decode_record(record, registry)


class RecordSchemaDiscoveryTests(unittest.IsolatedAsyncioTestCase):
    async def open_replay(self, lines: list[str]) -> ReplayTransport:
        transport = ReplayTransport({COMMAND: lines})
        await transport.open()
        self.addAsyncCleanup(transport.close)
        return transport

    async def test_complete_discovery(self) -> None:
        transport = await self.open_replay([*RECORDS, "OK GET_RECORD_SCHEMAS 38"])
        registry = await RecordSchemaDiscoveryService(transport).get_schemas()
        self.assertIsNotNone(registry.find("C", 1))

    async def test_partial_error_never_publishes_registry(self) -> None:
        transport = await self.open_replay([SMALL[0], "ERROR GET_RECORD_SCHEMAS INTERNAL_ERROR 1"])
        with self.assertRaises(TransportCommandError):
            await RecordSchemaDiscoveryService(transport).get_schemas()

    async def test_invalid_metadata_after_success_is_rejected(self) -> None:
        transport = await self.open_replay([SMALL[0], "OK GET_RECORD_SCHEMAS 1"])
        with self.assertRaises(ProtocolError):
            await RecordSchemaDiscoveryService(transport).get_schemas()

    async def test_terminal_count_mismatch(self) -> None:
        transport = await self.open_replay([*SMALL, "OK GET_RECORD_SCHEMAS 3"])
        with self.assertRaises(TransportCommunicationError):
            await RecordSchemaDiscoveryService(transport).get_schemas()

    async def test_service_does_not_open_or_close_transport(self) -> None:
        transport = AsyncMock(spec=Transport)
        failure = RuntimeError("Injected failure")
        transport.execute.side_effect = failure
        with self.assertRaises(RuntimeError):
            await RecordSchemaDiscoveryService(transport, timeout_s=0.2).get_schemas()
        transport.execute.assert_awaited_once_with(COMMAND, timeout_s=0.2)
        transport.open.assert_not_awaited()
        transport.close.assert_not_awaited()
