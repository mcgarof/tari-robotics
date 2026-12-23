"""Flight recorder projection, measured time axis and unit conversion tests."""

import unittest
from dataclasses import FrozenInstanceError

from tari_engineering.models.record_schema import DecodedRecord, WireType
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.record_decoder import decode_record
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry
from tari_engineering.services.flight_recorder import FlightRecorder, FlightRecorderService
from tari_engineering.services.flight_time_series import build_flight_time_series
from tari_engineering.transport.replay import ReplayTransport

_METADATA = (
    "SCHEMA,1,F,1,Fast,6",
    "FIELD,1,F,1,0,timestamp_us,UINT32,us",
    "FIELD,1,F,1,1,pitch,INT16,mrad",
    "ENUM_VALUE,1,F,1,1,-32768,INVALID",
    "FIELD,1,F,1,2,pitch_rate,INT16,mrad/s",
    "FIELD,1,F,1,3,left_wheel_speed,INT16,0.01rad/s",
    "FIELD,1,F,1,4,left_torque,INT16,mNm",
    "FIELD,1,F,1,5,future_speed,INT16,mm/s",
    "SCHEMA,1,S,1,Slow,5",
    "FIELD,1,S,1,0,robot_mode,UINT8,-",
    "ENUM_VALUE,1,S,1,0,2,RUNNING",
    "FIELD,1,S,1,1,timestamp_us,UINT32,us",
    "FIELD,1,S,1,2,status_flags,UINT8,-",
    "FIELD,1,S,1,3,future_measurement,INT16,future_unit",
    "FIELD,1,S,1,4,ready,BOOL,-",
    "SCHEMA,1,F,2,FastV2,1",
    "FIELD,1,F,2,0,timestamp_us,UINT32,us",
)
_REGISTRY = parse_record_schema_registry(_METADATA)


def _decode(raw: str) -> DecodedRecord:
    record = decode_record(raw, _REGISTRY)
    assert record is not None
    return record


def _fast(timestamp: int, pitch: int = 1000) -> DecodedRecord:
    return _decode(f"F,1,{timestamp},{pitch},-250,1234,-1500,500")


class FlightTimeSeriesTests(unittest.TestCase):
    def test_empty_dump_has_no_origin_or_channels(self) -> None:
        result = build_flight_time_series(())
        self.assertIsNone(result.record_type)
        self.assertIsNone(result.record_version)
        self.assertIsNone(result.origin_timestamp_us)
        self.assertEqual(result.elapsed_us, ())
        self.assertEqual(result.channels, ())

    def test_measured_time_and_all_known_unit_conversions(self) -> None:
        records = (_fast(100), _fast(1350, 2000))
        result = build_flight_time_series(records)
        self.assertEqual((result.record_type, result.record_version), ("F", 1))
        self.assertEqual(result.origin_timestamp_us, 100)
        self.assertEqual(result.elapsed_us, (0, 1250))
        self.assertEqual(
            [(item.name, item.source_unit, item.unit) for item in result.channels],
            [
                ("pitch", "mrad", "rad"),
                ("pitch_rate", "mrad/s", "rad/s"),
                ("left_wheel_speed", "0.01rad/s", "rad/s"),
                ("left_torque", "mNm", "Nm"),
                ("future_speed", "mm/s", "m/s"),
            ],
        )
        for channel, expected in zip(
            result.channels,
            [(1.0, 2.0), (-0.25, -0.25), (12.34, 12.34), (-1.5, -1.5), (0.5, 0.5)],
            strict=True,
        ):
            self.assertEqual(channel.values, expected)

    def test_invalid_measurements_are_gaps_without_modifying_dump(self) -> None:
        records = (_fast(0, -32768), _fast(1000, -32767), _fast(2000, 32767))
        result = build_flight_time_series(records)
        self.assertEqual(result.channels[0].values, (None, -32.767, 32.767))
        self.assertEqual(records[0].fields[1].value, -32768)
        self.assertEqual(records[0].fields[1].symbolic_name, "INVALID")
        self.assertEqual(records[0].raw, "F,1,0,-32768,-250,1234,-1500,500")

    def test_unknown_units_and_discrete_values_are_preserved(self) -> None:
        result = build_flight_time_series(
            (_decode("S,1,2,100,17,-32768,1"), _decode("S,1,2,5100,0,12,0"))
        )
        self.assertEqual(result.elapsed_us, (0, 5000))
        self.assertEqual(
            [item.name for item in result.channels],
            ["robot_mode", "status_flags", "future_measurement", "ready"],
        )
        mode, flags, future, ready = result.channels
        self.assertEqual(mode.values, (2, 2))
        self.assertEqual(flags.values, (17, 0))
        self.assertEqual((future.source_unit, future.unit), ("future_unit", "future_unit"))
        self.assertEqual(future.values, (-32768, 12))
        self.assertEqual(ready.wire_type, WireType.BOOL)
        self.assertEqual(ready.values, (1, 0))
        self.assertTrue(all(type(value) is int for value in ready.values))

    def test_timestamp_rollover(self) -> None:
        result = build_flight_time_series((_fast(4294967000), _fast(704), _fast(1804)))
        self.assertEqual(result.origin_timestamp_us, 4294967000)
        self.assertEqual(result.elapsed_us, (0, 1000, 2100))

    def test_duplicate_timestamps_and_gaps_not_reconstructed(self) -> None:
        result = build_flight_time_series((_fast(1000), _fast(1000), _fast(8500)))
        self.assertEqual(result.elapsed_us, (0, 0, 7500))

    def test_backward_and_ambiguous_timestamps_rejected(self) -> None:
        for timestamps in ((1000, 999), (0, 0x80000000), (10, 0xFFFFFFFF)):
            with self.subTest(timestamps=timestamps), self.assertRaises(ProtocolError):
                build_flight_time_series(tuple(_fast(timestamp) for timestamp in timestamps))

    def test_mixed_types_and_versions_rejected(self) -> None:
        for other in (_decode("S,1,2,100,0,0,1"), _decode("F,2,100")):
            with self.subTest(other=other.raw), self.assertRaises(ProtocolError):
                build_flight_time_series((_fast(0), other))

    def test_bad_timestamp_metadata_rejected(self) -> None:
        for descriptor in (
            "FIELD,1,F,1,0,time,UINT32,us",
            "FIELD,1,F,1,0,timestamp_us,UINT16,us",
            "FIELD,1,F,1,0,timestamp_us,UINT32,ms",
        ):
            with self.subTest(descriptor=descriptor):
                registry = parse_record_schema_registry(("SCHEMA,1,F,1,Fast,1", descriptor))
                record = decode_record("F,1,100", registry)
                assert record is not None
                with self.assertRaises(ProtocolError):
                    build_flight_time_series((record,))

    def test_invalid_timestamp_symbol_rejected(self) -> None:
        registry = parse_record_schema_registry(
            (
                "SCHEMA,1,F,1,Fast,1",
                "FIELD,1,F,1,0,timestamp_us,UINT32,us",
                "ENUM_VALUE,1,F,1,0,1,INVALID",
            )
        )
        record = decode_record("F,1,1", registry)
        assert record is not None
        with self.assertRaises(ProtocolError):
            build_flight_time_series((record,))

    def test_non_flight_records_rejected(self) -> None:
        registry = parse_record_schema_registry(
            ("SCHEMA,1,C,1,CanStats,1", "FIELD,1,C,1,0,timestamp_us,UINT32,us")
        )
        record = decode_record("C,1,100", registry)
        assert record is not None
        with self.assertRaises(ProtocolError):
            build_flight_time_series((record,))

    def test_inconsistent_layout_rejected(self) -> None:
        registry = parse_record_schema_registry(
            ("SCHEMA,1,F,1,Fast,1", "FIELD,1,F,1,0,timestamp_us,UINT32,us")
        )
        record = decode_record("F,1,100", registry)
        assert record is not None
        with self.assertRaises(ProtocolError):
            build_flight_time_series((_fast(0), record))

    def test_result_is_immutable(self) -> None:
        result = build_flight_time_series((_fast(1000),))
        with self.assertRaises(FrozenInstanceError):
            result.elapsed_us = ()  # type: ignore[misc]
        with self.assertRaises(FrozenInstanceError):
            result.channels[0].values = ()  # type: ignore[misc]


class FlightTimeSeriesIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_fast_dump_preserves_every_sample(self) -> None:
        raw = [f"F,1,{index * 1000},1000,-250,1234,-1500,500" for index in range(3200)]
        transport = ReplayTransport({"DUMP_FAST": [*raw, "OK DUMP_FAST 3200"]})
        await transport.open()
        self.addAsyncCleanup(transport.close)
        records = await FlightRecorderService(transport).read(FlightRecorder.FAST, _REGISTRY)
        result = build_flight_time_series(records)
        self.assertEqual(len(result.elapsed_us), 3200)
        self.assertEqual(result.elapsed_us[-1], 3_199_000)
        self.assertTrue(all(len(channel.values) == 3200 for channel in result.channels))
        self.assertEqual(result.channels[0].values, (1.0,) * 3200)
