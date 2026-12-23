"""Tests for dynamic command registry parsing and discovery."""

import unittest
from unittest.mock import AsyncMock

from pydantic import ValidationError

from tari_engineering.models.command_registry import (
    CommandAccess,
    CommandArguments,
    CommandCategory,
)
from tari_engineering.protocol.command_registry_parser import parse_command_registry
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.services.command_discovery import CommandDiscoveryService
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import (
    TransportCommandError,
    TransportCommunicationError,
    TransportConnectionError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport

COMMAND = "GET_COMMANDS"
SELF = "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE"
RECORDS = (
    "CMD,1,DUMP_EVENTS,EVENTS,READ_ONLY,NONE",
    "CMD,1,DUMP_FAST,FLIGHT_RECORDER,READ_ONLY,NONE",
    "CMD,1,DUMP_SLOW,FLIGHT_RECORDER,READ_ONLY,NONE",
    "CMD,1,CLEAR_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE",
    "CMD,1,REARM_FLIGHT,FLIGHT_RECORDER,DESTRUCTIVE,NONE",
    "CMD,1,SNAPSHOT_FAST,FLIGHT_RECORDER,STATE_CHANGING,NONE",
    "CMD,1,SNAPSHOT_SLOW,FLIGHT_RECORDER,STATE_CHANGING,NONE",
    "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE",
    "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS",
    "CMD,1,GET_CAN_STATS,DIAGNOSTICS,READ_ONLY,NONE",
    "CMD,1,EVENTS_ON,EVENTS,STATE_CHANGING,NONE",
    "CMD,1,EVENTS_OFF,EVENTS,STATE_CHANGING,NONE",
    SELF,
    "CMD,1,GET_PARAM_DESCRIPTORS,PARAMETERS,READ_ONLY,NONE",
    "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE",
)
TERMINAL = "OK GET_COMMANDS 15"


class CommandRegistryParserTests(unittest.TestCase):
    def test_current_firmware_registry(self) -> None:
        registry = parse_command_registry(RECORDS)
        self.assertEqual(registry.format_version, 1)
        self.assertEqual(len(registry.commands), 15)
        self.assertEqual(
            {command.name for command in registry.commands},
            {record.split(",")[2] for record in RECORDS},
        )
        params = registry.find("SET_PARAMS")
        assert params is not None
        self.assertEqual(params.category, CommandCategory.PARAMETERS)
        self.assertEqual(params.access, CommandAccess.STATE_CHANGING)
        self.assertEqual(params.arguments, CommandArguments.NAMED_PARAMETERS)
        clear = registry.find("CLEAR_FLIGHT")
        assert clear is not None
        self.assertEqual(clear.access, CommandAccess.DESTRUCTIVE)
        self.assertIsNone(registry.find("set_params"))
        self.assertIsNone(registry.find("MISSING"))

    def test_order_and_registry_size_are_not_fixed(self) -> None:
        registry = parse_command_registry(RECORDS)
        reversed_registry = parse_command_registry(RECORDS[::-1])
        for record in RECORDS:
            name = record.split(",")[2]
            self.assertEqual(reversed_registry.find(name), registry.find(name))

        extended = parse_command_registry(
            [SELF, "CMD,1,GET_NEW_TELEMETRY,DIAGNOSTICS,READ_ONLY,NONE"]
        )
        self.assertEqual(len(extended.commands), 2)
        self.assertIsNotNone(extended.find("GET_NEW_TELEMETRY"))
        self.assertIsNone(extended.find("GET_PARAMS"))

    def test_registry_and_descriptors_are_immutable(self) -> None:
        registry = parse_command_registry([SELF])
        with self.assertRaises(ValidationError):
            registry.commands = ()
        with self.assertRaises(ValidationError):
            registry.commands[0].name = "OTHER"

    def test_invalid_structure_schema_and_enums(self) -> None:
        for record in (
            "OTHER,1,NEW,SYSTEM,READ_ONLY,NONE",
            "CMD,2,NEW,SYSTEM,READ_ONLY,NONE",
            "CMD,1,NEW,SYSTEM,READ_ONLY",
            "CMD,1,NEW,SYSTEM,READ_ONLY,NONE,extra",
            "CMD,1,NEW,UNKNOWN,READ_ONLY,NONE",
            "CMD,1,NEW,SYSTEM,UNKNOWN,NONE",
            "CMD,1,NEW,SYSTEM,READ_ONLY,UNKNOWN",
            "CMD,1,NEW,SYSTEM,READ_ONLY,NONE\n",
        ):
            with self.subTest(record=record), self.assertRaises(ProtocolError):
                parse_command_registry([SELF, record])

    def test_invalid_wire_names(self) -> None:
        for name in ("", "UNKNOWN", "lower", "WITH SPACE", "1INVALID", "A" * 33, "A-é"):
            with self.subTest(name=name), self.assertRaises(ProtocolError):
                parse_command_registry([SELF, f"CMD,1,{name},SYSTEM,READ_ONLY,NONE"])

    def test_duplicate_names_even_if_metadata_differs(self) -> None:
        for record in (SELF, SELF.replace("SYSTEM", "EVENTS")):
            with self.subTest(record=record), self.assertRaises(ProtocolError):
                parse_command_registry([SELF, record])

    def test_self_descriptor_is_required_and_must_be_valid(self) -> None:
        for records in (
            [],
            ["CMD,1,OTHER,SYSTEM,READ_ONLY,NONE"],
            [SELF.replace("SYSTEM", "EVENTS")],
            [SELF.replace("READ_ONLY", "STATE_CHANGING")],
            [SELF.replace("NONE", "NAMED_PARAMETERS")],
        ):
            with self.subTest(records=records), self.assertRaises(ProtocolError):
                parse_command_registry(records)


class CommandDiscoveryServiceTests(unittest.IsolatedAsyncioTestCase):
    async def open_replay(self, records: list[str]) -> ReplayTransport:
        transport = ReplayTransport({COMMAND: records})
        await transport.open()
        self.addAsyncCleanup(transport.close)
        return transport

    async def test_complete_repeated_discovery(self) -> None:
        transport = await self.open_replay([*RECORDS, TERMINAL])
        service = CommandDiscoveryService(transport)
        first = await service.get_commands()
        second = await service.get_commands()
        self.assertEqual(first, second)
        self.assertIsNot(first, second)
        self.assertEqual(len(first.commands), 15)

    async def test_live_events_are_not_command_descriptors(self) -> None:
        transport = await self.open_replay([SELF, "EVENT E,1,100,0,0,1", "OK GET_COMMANDS 1"])
        registry = await CommandDiscoveryService(transport).get_commands()
        self.assertEqual(len(registry.commands), 1)
        self.assertEqual(transport.event_queue_stats().pending, 1)
        await transport.receive_event()

    async def test_device_error_does_not_return_partial_registry(self) -> None:
        transport = await self.open_replay([SELF, "ERROR GET_COMMANDS INTERNAL_ERROR 1"])
        with self.assertRaises(TransportCommandError) as error:
            await CommandDiscoveryService(transport).get_commands()
        self.assertEqual(error.exception.response.records, (SELF,))

    async def test_success_terminal_with_duplicate_data_is_invalid(self) -> None:
        transport = await self.open_replay([SELF, SELF, "OK GET_COMMANDS 2"])
        with self.assertRaises(ProtocolError):
            await CommandDiscoveryService(transport).get_commands()

    async def test_success_terminal_with_no_data_is_invalid(self) -> None:
        transport = await self.open_replay(["OK GET_COMMANDS 0"])
        with self.assertRaises(ProtocolError):
            await CommandDiscoveryService(transport).get_commands()

    async def test_terminal_count_mismatch(self) -> None:
        transport = await self.open_replay([SELF, "OK GET_COMMANDS 2"])
        with self.assertRaises(TransportCommunicationError):
            await CommandDiscoveryService(transport).get_commands()

    async def test_incomplete_response_times_out(self) -> None:
        transport = await self.open_replay([SELF])
        with self.assertRaises(TransportTimeoutError):
            await CommandDiscoveryService(transport, timeout_s=0.01).get_commands()

    async def test_closed_transport(self) -> None:
        transport = ReplayTransport({COMMAND: [SELF, "OK GET_COMMANDS 1"]})
        with self.assertRaises(TransportConnectionError):
            await CommandDiscoveryService(transport).get_commands()

    async def test_service_does_not_retry_or_manage_lifecycle(self) -> None:
        transport = AsyncMock(spec=Transport)
        failure = TransportTimeoutError("Injected failure")
        transport.execute.side_effect = failure
        with self.assertRaises(TransportTimeoutError) as error:
            await CommandDiscoveryService(transport, timeout_s=0.5).get_commands()
        self.assertIs(error.exception, failure)
        transport.execute.assert_awaited_once_with(COMMAND, timeout_s=0.5)
        transport.open.assert_not_awaited()
        transport.close.assert_not_awaited()

    def test_invalid_timeout(self) -> None:
        for timeout_s in (0.0, -1.0, float("inf"), float("nan")):
            with self.subTest(timeout_s=timeout_s), self.assertRaises(ValueError):
                CommandDiscoveryService(AsyncMock(spec=Transport), timeout_s=timeout_s)
