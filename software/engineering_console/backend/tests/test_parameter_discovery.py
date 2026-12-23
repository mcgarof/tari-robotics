"""Tests for static parameter metadata, runtime reads and snapshot consistency."""

import struct
import unittest
from unittest.mock import AsyncMock, call

from pydantic import ValidationError

from tari_engineering.models.control_parameters import (
    FLOAT32_MAX,
    BoundKind,
    ParameterSnapshot,
    ParameterType,
)
from tari_engineering.protocol.control_parameters_parser import (
    parse_parameter_registry,
    parse_parameter_values,
)
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.services.parameter_discovery import ParameterDiscoveryService
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import (
    TransportCommandError,
    TransportCommunicationError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

DESCRIPTORS = (
    "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0,NONE,-,NONE,-",
    "PARAM_DESC,1,kdBalance,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-",
    "PARAM_DESC,1,kpSpeed,FLOAT32,Nm/(m/s),0,NONE,-,NONE,-",
    "PARAM_DESC,1,kiSpeed,FLOAT32,Nm/m,0,NONE,-,NONE,-",
    "PARAM_DESC,1,maxSpeedIntegralTorque,FLOAT32,Nm,0,INCLUSIVE,0,NONE,-",
    "PARAM_DESC,1,kpYaw,FLOAT32,Nm/rad,0,NONE,-,NONE,-",
    "PARAM_DESC,1,kdYaw,FLOAT32,Nm/(rad/s),0,NONE,-,NONE,-",
    "PARAM_DESC,1,wheelRadius,FLOAT32,m,0.0825499967,EXCLUSIVE,0,NONE,-",
    "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-",
)
# Runtime values differ from boot defaults and intentionally reverse the order.
VALUES = (
    "PARAMS maxTorque=9.000000 wheelRadius=0.125000 kdYaw=-7.000000 "
    "kpYaw=6.000000 maxSpeedIntegralTorque=5.000000 kiSpeed=-4.000000 "
    "kpSpeed=3.000000 kdBalance=-2.000000 kpBalance=1.000000"
)
ONE = DESCRIPTORS[-1]


class ParameterParserTests(unittest.TestCase):
    def test_complete_metadata(self) -> None:
        registry = parse_parameter_registry(DESCRIPTORS)
        self.assertEqual(len(registry.descriptors), 9)
        self.assertEqual(registry.format_version, 1)
        radius = registry.find("wheelRadius")
        assert radius is not None
        self.assertEqual(radius.unit, "m")
        self.assertEqual(radius.value_type, ParameterType.FLOAT32)
        self.assertEqual(radius.boot_default, struct.unpack("!f", struct.pack("!f", 0.08255))[0])
        self.assertEqual(radius.minimum.kind, BoundKind.EXCLUSIVE)
        self.assertEqual(radius.minimum.value, 0)
        self.assertEqual(radius.maximum.kind, BoundKind.NONE)
        self.assertIsNone(radius.maximum.value)

        integral = registry.find("maxSpeedIntegralTorque")
        assert integral is not None
        self.assertEqual(integral.boot_default, 0)
        self.assertEqual(integral.minimum.kind, BoundKind.INCLUSIVE)
        self.assertIsNone(registry.find("WheelRadius"))

    def test_optional_upper_bound_and_scientific_notation(self) -> None:
        registry = parse_parameter_registry(
            ["PARAM_DESC,1,newParam,FLOAT32,m,1e-3,EXCLUSIVE,0,INCLUSIVE,1e-3"]
        )
        item = registry.descriptors[0]
        self.assertEqual(item.maximum.kind, BoundKind.INCLUSIVE)
        self.assertEqual(item.boot_default, item.maximum.value)
        self.assertIsNotNone(registry.find("newParam"))

    def test_float32_boundary_and_subnormal_precision(self) -> None:
        records = (
            "PARAM_DESC,1,max,FLOAT32,unit,3.40282347e+38,NONE,-,NONE,-",
            "PARAM_DESC,1,small,FLOAT32,unit,1.40129846e-45,EXCLUSIVE,0,NONE,-",
        )
        maximum, minimum = parse_parameter_registry(records).descriptors
        self.assertEqual(maximum.boot_default, FLOAT32_MAX)
        self.assertEqual(minimum.boot_default, 2.0**-149)

    def test_invalid_metadata_structure(self) -> None:
        for record in (
            ONE.replace("PARAM_DESC", "OTHER"),
            ONE.replace("DESC,1", "DESC,2"),
            ONE.removesuffix(",-"),
            ONE + ",extra",
            ONE.replace("FLOAT32", "INT32"),
            ONE.replace("maxTorque", ""),
            ONE.replace("maxTorque", "has=equals"),
            ONE.replace(",Nm,", ",n m,"),
            ONE.replace(",Nm,", ",,"),
        ):
            with self.subTest(record=record), self.assertRaises(ProtocolError):
                parse_parameter_registry([record])

    def test_invalid_metadata_numbers(self) -> None:
        for value in ("nan", "inf", "1_000", "1e100", "1e-100", " 5", "١"):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                parse_parameter_registry([ONE.replace(",5,", f",{value},")])

    def test_invalid_metadata_bounds(self) -> None:
        for suffix in (
            "NONE,0,NONE,-",
            "INCLUSIVE,-,NONE,-",
            "UNKNOWN,0,NONE,-",
            "EXCLUSIVE,5,NONE,-",
            "INCLUSIVE,6,NONE,-",
            "NONE,-,EXCLUSIVE,5",
            "INCLUSIVE,6,INCLUSIVE,4",
            "NONE,-,NONE,0",
        ):
            with self.subTest(suffix=suffix), self.assertRaises(ProtocolError):
                parse_parameter_registry(["PARAM_DESC,1,x,FLOAT32,m,5," + suffix])

    def test_empty_or_duplicate_registry(self) -> None:
        for records in ([], [ONE, ONE.replace(",5,", ",6,")]):
            with self.subTest(records=records), self.assertRaises(ProtocolError):
                parse_parameter_registry(records)

    def test_current_values_are_not_defaults(self) -> None:
        current = parse_parameter_values([VALUES])
        self.assertEqual(len(current.values), 9)
        torque = current.find("maxTorque")
        assert torque is not None
        self.assertEqual(torque.value, 9.0)
        self.assertIsNone(current.find("MaxTorque"))
        self.assertIsNone(current.find("absent"))

    def test_invalid_value_structure_and_names(self) -> None:
        for records in (
            [],
            [VALUES, VALUES],
            ["PARAMS"],
            ["OTHER x=1.000000"],
            ["PARAMS x=1.000000 x=2.000000"],
            ["PARAMS x=1.000000  y=2.000000"],
            ["PARAMS x=1.000000 "],
            ["PARAMS =1.000000"],
            ["PARAMS x,y=1.000000"],
            ["PARAMS x==1.000000"],
        ):
            with self.subTest(records=records), self.assertRaises(ProtocolError):
                parse_parameter_values(records)

    def test_invalid_current_numbers(self) -> None:
        for value in ("", "NaN", "inf", "1e0", "1", "1.12345", "1.1234567", "١.000000"):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                parse_parameter_values([f"PARAMS x={value}"])
        with self.assertRaises(ProtocolError):
            parse_parameter_values(["PARAMS x=" + "9" * 100 + ".000000"])

    def test_metadata_and_values_are_immutable(self) -> None:
        registry = parse_parameter_registry([ONE])
        current = parse_parameter_values(["PARAMS maxTorque=5.000000"])
        snapshot = ParameterSnapshot(registry=registry, current=current)
        with self.assertRaises(ValidationError):
            snapshot.registry.descriptors[0].minimum.value = 2.0
        with self.assertRaises(ValidationError):
            snapshot.current.values[0].value = 7.0

    def test_snapshot_matches_by_name_not_order(self) -> None:
        registry = parse_parameter_registry(DESCRIPTORS)
        current = parse_parameter_values([VALUES])
        snapshot = ParameterSnapshot(registry=registry, current=current)
        self.assertEqual(snapshot.registry.descriptors[0].name, "kpBalance")
        self.assertEqual(snapshot.current.values[0].name, "maxTorque")

    def test_rounded_value_is_not_validated_against_exclusive_bound(self) -> None:
        registry = parse_parameter_registry([ONE])
        current = parse_parameter_values(["PARAMS maxTorque=0.000000"])
        # A tiny positive float32 could have been rounded to zero in GET_PARAMS.
        snapshot = ParameterSnapshot(registry=registry, current=current)
        self.assertEqual(snapshot.current.values[0].value, 0.0)


class ParameterDiscoveryServiceTests(unittest.IsolatedAsyncioTestCase):
    async def open_replay(self, descriptors: list[str], values: list[str]) -> ReplayTransport:
        transport = ReplayTransport({"GET_PARAM_DESCRIPTORS": descriptors, "GET_PARAMS": values})
        await transport.open()
        self.addAsyncCleanup(transport.close)
        return transport

    async def test_complete_snapshot_over_replay(self) -> None:
        transport = await self.open_replay(
            [*DESCRIPTORS, "OK GET_PARAM_DESCRIPTORS 9"],
            [VALUES, "OK GET_PARAMS 1"],
        )
        service = ParameterDiscoveryService(transport)
        snapshot = await service.get_snapshot()
        self.assertEqual(len(snapshot.registry.descriptors), 9)
        self.assertEqual(len(snapshot.current.values), 9)
        self.assertEqual(await service.get_snapshot(), snapshot)

    async def test_name_set_mismatch(self) -> None:
        for values in ("PARAMS other=1.000000", "PARAMS maxTorque=1.000000 other=2.000000"):
            with self.subTest(values=values):
                transport = await self.open_replay(
                    [ONE, "OK GET_PARAM_DESCRIPTORS 1"], [values, "OK GET_PARAMS 1"]
                )
                with self.assertRaises(ProtocolError):
                    await ParameterDiscoveryService(transport).get_snapshot()

    async def test_live_events_are_not_parameter_records(self) -> None:
        transport = await self.open_replay(
            [ONE, "EVENT E,1,100,0,0,1", "OK GET_PARAM_DESCRIPTORS 1"],
            ["PARAMS maxTorque=2.000000", "OK GET_PARAMS 1"],
        )
        snapshot = await ParameterDiscoveryService(transport).get_snapshot()
        self.assertEqual(snapshot.current.values[0].value, 2.0)
        self.assertEqual(transport.event_queue_stats().pending, 1)
        await transport.receive_event()

    async def test_device_error_does_not_publish_partial_registry(self) -> None:
        transport = await self.open_replay(
            [ONE, "ERROR GET_PARAM_DESCRIPTORS INTERNAL_ERROR 1"], []
        )
        with self.assertRaises(TransportCommandError) as error:
            await ParameterDiscoveryService(transport).get_snapshot()
        self.assertEqual(error.exception.response.records, (ONE,))

    async def test_values_error_after_successful_registry(self) -> None:
        transport = await self.open_replay(
            [ONE, "OK GET_PARAM_DESCRIPTORS 1"], ["ERROR GET_PARAMS INTERNAL_ERROR 0"]
        )
        with self.assertRaises(TransportCommandError):
            await ParameterDiscoveryService(transport).get_snapshot()

    async def test_terminal_count_mismatch(self) -> None:
        transport = await self.open_replay([ONE, "OK GET_PARAM_DESCRIPTORS 2"], [])
        with self.assertRaises(TransportCommunicationError):
            await ParameterDiscoveryService(transport).get_registry()

    async def test_timeout_without_terminal(self) -> None:
        transport = await self.open_replay([ONE], [])
        with self.assertRaises(TransportTimeoutError):
            await ParameterDiscoveryService(transport, timeout_s=0.01).get_snapshot()

    async def test_request_order_and_lifecycle_contract(self) -> None:
        transport = AsyncMock(spec=Transport)
        transport.execute.side_effect = [
            TransactionResponse((ONE,), TerminalResponse("GET_PARAM_DESCRIPTORS", 1)),
            TransactionResponse(("PARAMS maxTorque=7.000000",), TerminalResponse("GET_PARAMS", 1)),
        ]
        await ParameterDiscoveryService(transport, timeout_s=0.5).get_snapshot()
        self.assertEqual(
            transport.execute.await_args_list,
            [
                call("GET_PARAM_DESCRIPTORS", timeout_s=0.5),
                call("GET_PARAMS", timeout_s=0.5),
            ],
        )
        transport.open.assert_not_awaited()
        transport.close.assert_not_awaited()

    async def test_bad_registry_prevents_values_request(self) -> None:
        transport = AsyncMock(spec=Transport)
        transport.execute.return_value = TransactionResponse(
            ("BAD",), TerminalResponse("GET_PARAM_DESCRIPTORS", 1)
        )
        with self.assertRaises(ProtocolError):
            await ParameterDiscoveryService(transport).get_snapshot()
        transport.execute.assert_awaited_once_with("GET_PARAM_DESCRIPTORS", timeout_s=3.0)

    def test_invalid_timeout(self) -> None:
        for timeout_s in (0.0, -1.0, float("inf"), float("nan")):
            with self.subTest(timeout_s=timeout_s), self.assertRaises(ValueError):
                ParameterDiscoveryService(AsyncMock(spec=Transport), timeout_s=timeout_s)
