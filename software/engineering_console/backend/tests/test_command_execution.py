"""Tests for policy enforcement and generic transaction results."""

import asyncio
import unittest
from unittest.mock import AsyncMock

from tari_engineering.models.command_registry import CommandRegistry
from tari_engineering.protocol.command_registry_parser import parse_command_registry
from tari_engineering.services.command_execution import CommandDeniedError, CommandExecutionService
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommunicationError,
    TransportConnectionError,
    TransportSynchronizationError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

SELF = "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE"
PARAMS = "CMD,1,GET_PARAMS,PARAMETERS,READ_ONLY,NONE"
VALUES = "PARAMS maxTorque=7.000000"


class CommandExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.registry = parse_command_registry([SELF, PARAMS])

    async def service_with_replay(
        self, records: list[str]
    ) -> tuple[CommandExecutionService, ReplayTransport]:
        transport = ReplayTransport({"GET_PARAMS": records})
        await transport.open()
        self.addAsyncCleanup(transport.close)
        return CommandExecutionService(transport, timeout_s=0.1), transport

    async def test_complete_success_returns_unparsed_records(self) -> None:
        service, _ = await self.service_with_replay([VALUES, "OK GET_PARAMS 1"])
        response = await service.execute("GET_PARAMS", self.registry)
        self.assertEqual(response.records, (VALUES,))
        self.assertEqual(response.terminal, TerminalResponse("GET_PARAMS", 1))
        self.assertTrue(response.terminal.ok)

    async def test_valid_device_error_preserves_partial_records(self) -> None:
        service, _ = await self.service_with_replay([VALUES, "ERROR GET_PARAMS INTERNAL_ERROR 1"])
        response = await service.execute("GET_PARAMS", self.registry)
        self.assertEqual(response.records, (VALUES,))
        self.assertFalse(response.terminal.ok)
        self.assertEqual(response.terminal.error_reason, "INTERNAL_ERROR")

    async def test_semantically_invalid_data_is_returned_as_generic_text(self) -> None:
        service, _ = await self.service_with_replay(["not a parameter record", "OK GET_PARAMS 1"])
        response = await service.execute("GET_PARAMS", self.registry)
        self.assertEqual(response.records, ("not a parameter record",))
        self.assertTrue(response.terminal.ok)

    async def test_denial_never_performs_transport_io(self) -> None:
        transport = AsyncMock(spec=Transport)
        service = CommandExecutionService(transport)
        extended = parse_command_registry(
            [
                SELF,
                PARAMS,
                "CMD,1,SET_PARAMS,PARAMETERS,STATE_CHANGING,NAMED_PARAMETERS",
                "CMD,1,GET_FUTURE,DIAGNOSTICS,READ_ONLY,NONE",
            ]
        )
        requests: tuple[str, ...] = (
            "SET_PARAMS",
            "GET_FUTURE",
            "GET_CAN_STATS",
            "get_params",
            "GET_PARAMS ",
            "GET_PARAMS unexpected",
            "GET_PARAMS\nSET_PARAMS maxTorque=20",
            "",
            "UNKNOWN",
        )
        for name in requests:
            with self.subTest(name=name), self.assertRaises(CommandDeniedError):
                await service.execute(name, extended)
        transport.execute.assert_not_awaited()
        transport.open.assert_not_awaited()
        transport.close.assert_not_awaited()

    async def test_signature_mismatch_is_denied_before_io(self) -> None:
        transport = AsyncMock(spec=Transport)
        service = CommandExecutionService(transport)
        registry = parse_command_registry([SELF, PARAMS.replace("NONE", "NAMED_PARAMETERS")])
        with self.assertRaises(CommandDeniedError):
            await service.execute("GET_PARAMS", registry)
        transport.execute.assert_not_awaited()

    async def test_each_call_checks_supplied_registry_and_does_not_cache(self) -> None:
        response = TransactionResponse((VALUES,), TerminalResponse("GET_PARAMS", 1))
        transport = AsyncMock(spec=Transport)
        transport.execute.return_value = response
        service = CommandExecutionService(transport, timeout_s=1.5)
        self.assertIs(await service.execute("GET_PARAMS", self.registry), response)
        limited: CommandRegistry = parse_command_registry([SELF])
        with self.assertRaises(CommandDeniedError):
            await service.execute("GET_PARAMS", limited)
        transport.execute.assert_awaited_once_with("GET_PARAMS", timeout_s=1.5)
        transport.open.assert_not_awaited()
        transport.close.assert_not_awaited()

    async def test_transport_failures_propagate_without_retry_or_close(self) -> None:
        for error_type in (
            TransportBusyError,
            TransportTimeoutError,
            TransportCommunicationError,
            TransportConnectionError,
            TransportSynchronizationError,
        ):
            with self.subTest(error_type=error_type):
                transport = AsyncMock(spec=Transport)
                failure = error_type("test failure")
                transport.execute.side_effect = failure
                service = CommandExecutionService(transport)
                with self.assertRaises(error_type) as caught:
                    await service.execute("GET_PARAMS", self.registry)
                self.assertIs(caught.exception, failure)
                transport.execute.assert_awaited_once_with("GET_PARAMS", timeout_s=3.0)
                transport.close.assert_not_awaited()

    async def test_malformed_terminal_is_not_returned_as_valid_response(self) -> None:
        service, _ = await self.service_with_replay([VALUES, "OK GET_PARAMS 2"])
        with self.assertRaises(TransportCommunicationError):
            await service.execute("GET_PARAMS", self.registry)

    async def test_live_events_are_not_part_of_generic_response(self) -> None:
        service, transport = await self.service_with_replay(
            [VALUES, "EVENT E,1,100,0,0,1", "OK GET_PARAMS 1"]
        )
        response = await service.execute("GET_PARAMS", self.registry)
        self.assertEqual(response.records, (VALUES,))
        self.assertEqual(transport.event_queue_stats().pending, 1)
        await transport.receive_event()

    async def test_cancellation_propagates_to_caller(self) -> None:
        transport = AsyncMock(spec=Transport)
        transport.execute.side_effect = asyncio.CancelledError
        service = CommandExecutionService(transport)
        with self.assertRaises(asyncio.CancelledError):
            await service.execute("GET_PARAMS", self.registry)
        transport.execute.assert_awaited_once()
        transport.close.assert_not_awaited()

    def test_invalid_timeout_is_rejected(self) -> None:
        transport = AsyncMock(spec=Transport)
        for timeout_s in (0.0, -1.0, float("inf"), float("nan")):
            with self.subTest(timeout_s=timeout_s), self.assertRaises(ValueError):
                CommandExecutionService(transport, timeout_s=timeout_s)
