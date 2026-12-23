"""Tests for firmware identity parsing and replay-based identification."""

import unittest
from unittest.mock import AsyncMock

from pydantic import ValidationError

from tari_engineering.models.firmware_info import FirmwareInfo
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.firmware_info_parser import parse_firmware_info
from tari_engineering.services.firmware_identification import (
    FirmwareCompatibilityError,
    FirmwareIdentificationService,
    require_compatible_firmware,
)
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import (
    TransportCommandError,
    TransportCommunicationError,
    TransportConnectionError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport

COMMAND = "GET_FIRMWARE_INFO"
RECORD = "FW_INFO,1,TARI,NUCLEO_G474RE,4.4b.5b.5,1,0"
TERMINAL = "OK GET_FIRMWARE_INFO 1"


class FirmwareInfoParserTests(unittest.TestCase):
    def test_parse_valid_identity(self) -> None:
        info = parse_firmware_info([RECORD])
        self.assertIsInstance(info, FirmwareInfo)
        self.assertEqual(info.format_version, 1)
        self.assertEqual(info.product, "TARI")
        self.assertEqual(info.target, "NUCLEO_G474RE")
        self.assertEqual(info.firmware_revision, "4.4b.5b.5")
        self.assertEqual((info.protocol_major, info.protocol_minor), (1, 0))

    def test_immutable_identity(self) -> None:
        info = parse_firmware_info([RECORD])
        with self.assertRaises(ValidationError):
            info.product = "OTHER"

    def test_invalid_record_structure(self) -> None:
        for records in (
            [],
            [RECORD, RECORD],
            ["OTHER,1,TARI,NUCLEO_G474RE,rev,1,0"],
            ["FW_INFO,1,TARI,NUCLEO_G474RE,rev,1"],
            [RECORD + ",extra"],
            [RECORD.replace("FW_INFO,1", "FW_INFO,2")],
        ):
            with self.subTest(records=records), self.assertRaises(ProtocolError):
                parse_firmware_info(records)

    def test_invalid_identity_tokens(self) -> None:
        for index in (2, 3, 4):
            for value in ("", "with space", "tab\t", "line\n", "non-ascii-é"):
                fields = RECORD.split(",")
                fields[index] = value
                with self.subTest(index=index, value=value), self.assertRaises(ProtocolError):
                    parse_firmware_info([",".join(fields)])

    def test_invalid_protocol_numbers(self) -> None:
        for index in (5, 6):
            for value in ("", "-1", "+1", "1.0", " 1", "١", "4294967296", "0\n"):
                fields = RECORD.split(",")
                fields[index] = value
                with self.subTest(index=index, value=value), self.assertRaises(ProtocolError):
                    parse_firmware_info([",".join(fields)])

    def test_firmware_revision_is_opaque(self) -> None:
        info = parse_firmware_info([RECORD.replace("4.4b.5b.5", "dev-build+42")])
        self.assertEqual(info.firmware_revision, "dev-build+42")
        require_compatible_firmware(info)

    def test_valid_but_unsupported_identities(self) -> None:
        for record in (
            RECORD.replace("TARI", "OTHER"),
            RECORD.replace("NUCLEO_G474RE", "OTHER_TARGET"),
            RECORD.removesuffix("1,0") + "2,0",
            RECORD.removesuffix("1,0") + "1,1",
        ):
            with self.subTest(record=record):
                info = parse_firmware_info([record])
                with self.assertRaises(FirmwareCompatibilityError) as error:
                    require_compatible_firmware(info)
                self.assertIs(error.exception.info, info)


class FirmwareIdentificationServiceTests(unittest.IsolatedAsyncioTestCase):
    async def open_replay(self, records: list[str]) -> ReplayTransport:
        transport = ReplayTransport({COMMAND: records})
        await transport.open()
        self.addAsyncCleanup(transport.close)
        return transport

    async def test_identify_and_repeated_requests(self) -> None:
        transport = await self.open_replay([RECORD, TERMINAL])
        service = FirmwareIdentificationService(transport)
        first = await service.identify()
        second = await service.identify()
        self.assertEqual(first, second)
        self.assertIsNot(first, second)

    async def test_valid_unsupported_identity_can_be_inspected(self) -> None:
        record = RECORD.removesuffix("1,0") + "2,0"
        transport = await self.open_replay([record, TERMINAL])
        service = FirmwareIdentificationService(transport)
        info = await service.get_info()
        self.assertEqual(info.protocol_major, 2)
        with self.assertRaises(FirmwareCompatibilityError) as error:
            await service.identify()
        self.assertEqual(error.exception.info, info)

    async def test_legacy_firmware_error_is_not_a_successful_handshake(self) -> None:
        transport = await self.open_replay(["ERROR GET_FIRMWARE_INFO INVALID_COMMAND 0"])
        with self.assertRaises(TransportCommandError) as error:
            await FirmwareIdentificationService(transport).identify()
        self.assertEqual(error.exception.response.terminal.error_reason, "INVALID_COMMAND")
        self.assertEqual(error.exception.response.records, ())

    async def test_failed_response_preserves_partial_data(self) -> None:
        transport = await self.open_replay(["PARTIAL", "ERROR GET_FIRMWARE_INFO INTERNAL_ERROR 1"])
        with self.assertRaises(TransportCommandError) as error:
            await FirmwareIdentificationService(transport).identify()
        self.assertEqual(error.exception.response.records, ("PARTIAL",))

    async def test_malformed_success_response(self) -> None:
        transport = await self.open_replay(["OTHER", TERMINAL])
        with self.assertRaises(ProtocolError):
            await FirmwareIdentificationService(transport).identify()

    async def test_terminal_count_mismatch(self) -> None:
        transport = await self.open_replay([RECORD, "OK GET_FIRMWARE_INFO 0"])
        with self.assertRaises(TransportCommunicationError):
            await FirmwareIdentificationService(transport).identify()

    async def test_live_events_are_not_identity_records(self) -> None:
        transport = await self.open_replay([RECORD, "EVENT E,1,100,0,0,1", TERMINAL])
        info = await FirmwareIdentificationService(transport).identify()
        self.assertEqual(info.product, "TARI")
        self.assertEqual(transport.event_queue_stats().pending, 1)
        await transport.receive_event()
        self.assertEqual(transport.event_queue_stats().pending, 0)

    async def test_timeout_without_terminal(self) -> None:
        transport = await self.open_replay([RECORD])
        with self.assertRaises(TransportTimeoutError):
            await FirmwareIdentificationService(transport, timeout_s=0.01).identify()

    async def test_closed_transport(self) -> None:
        transport = ReplayTransport({COMMAND: [RECORD, TERMINAL]})
        with self.assertRaises(TransportConnectionError):
            await FirmwareIdentificationService(transport).identify()

    async def test_no_retry_or_lifecycle_changes(self) -> None:
        transport = AsyncMock(spec=Transport)
        failure = TransportTimeoutError("Injected failure")
        transport.execute.side_effect = failure
        with self.assertRaises(TransportTimeoutError) as error:
            await FirmwareIdentificationService(transport, timeout_s=0.5).identify()
        self.assertIs(error.exception, failure)
        transport.execute.assert_awaited_once_with(COMMAND, timeout_s=0.5)
        transport.open.assert_not_awaited()
        transport.close.assert_not_awaited()

    def test_invalid_timeout(self) -> None:
        for timeout_s in (0.0, -1.0, float("inf"), float("nan")):
            with self.subTest(timeout_s=timeout_s), self.assertRaises(ValueError):
                FirmwareIdentificationService(AsyncMock(spec=Transport), timeout_s=timeout_s)
