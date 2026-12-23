"""Motion profile encoding and explicit, non-retrying service outcomes."""

import asyncio
import struct
import unittest
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from httpx import Response
from pydantic import ValidationError

from tari_engineering.models.motion_test import (
    MotionStepRequest,
    MotionTestAction,
    MotionTestActionOutcome,
    MotionTestActionResult,
)
from tari_engineering.models.session import Capability, SessionState
from tari_engineering.protocol.command_registry_parser import parse_command_registry
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.protocol.motion_test import (
    MotionTestRequestError,
    build_start_motion_test_command,
)
from tari_engineering.protocol.record_schema_parser import parse_record_schema_registry
from tari_engineering.services.command_execution import CommandDeniedError
from tari_engineering.services.motion_test import MotionTestOutcomeUnknown, MotionTestService
from tari_engineering.services.session_manager import SessionManager, SessionOperationError
from tari_engineering.session_api import create_app
from tari_engineering.transport.base import Transport
from tari_engineering.transport.demo import create_demo_transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommandError,
    TransportCommunicationError,
    TransportConnectionError,
    TransportSynchronizationError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

_COMMANDS = (
    "CMD,1,GET_COMMANDS,SYSTEM,READ_ONLY,NONE",
    "CMD,1,GET_MOTION_TEST_STATUS,DIAGNOSTICS,READ_ONLY,NONE",
    "CMD,1,START_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NAMED_PARAMETERS",
    "CMD,1,ABORT_MOTION_TEST,DIAGNOSTICS,STATE_CHANGING,NONE",
)
# Independent metadata fixture. Actual numeric symbols are advertised by firmware.
_FIELDS = (
    ("selection", "UINT8", "-", ("UNAVAILABLE", "NORMAL", "TEST")),
    ("last_command_owner", "UINT8", "-", ("NONE", "EXTERNAL_COMMAND", "LOCAL_TEST")),
    ("state", "UINT8", "-", ("IDLE", "RUNNING", "COMPLETED", "ABORTED")),
    (
        "abort_reason",
        "UINT8",
        "-",
        ("NONE", "OPERATOR_REQUEST", "PERMISSION_LOST", "CLOCK_DISCONTINUITY"),
    ),
    ("elapsed_ms", "UINT32", "ms", ()),
    ("duration_ms", "UINT32", "ms", ()),
    ("max_duration_ms", "UINT32", "ms", ()),
)


def metadata(*, reversed_fields: bool = False, code_offset: int = 0) -> list[str]:
    fields = _FIELDS[::-1] if reversed_fields else _FIELDS
    records = ["SCHEMA,1,M,1,MotionTestStatus,7"]
    for index, (name, wire_type, unit, symbols) in enumerate(fields):
        records.append(f"FIELD,1,M,1,{index},{name},{wire_type},{unit}")
        for code, symbol in enumerate(symbols):
            records.append(f"ENUM_VALUE,1,M,1,{index},{code + code_offset},{symbol}")
    return records


def request(**overrides: object) -> MotionStepRequest:
    return MotionStepRequest.model_validate(
        {
            "profile": "STEP",
            "velocity": 0.125,
            "steering": -0.25,
            "baseline_ms": 0,
            "excitation_ms": 100,
            "recovery_ms": 20,
            **overrides,
        }
    )


_WIRE_START = (
    "START_MOTION_TEST profile=STEP velocity=0.125 steering=-0.25 "
    "baseline_ms=0 excitation_ms=100 recovery_ms=20"
)


class MotionStepRequestTests(unittest.TestCase):
    def test_capture_is_an_optional_wire_intent_not_part_of_the_step_profile(self) -> None:
        self.assertEqual(build_start_motion_test_command(request()), _WIRE_START)
        self.assertEqual(
            build_start_motion_test_command(request(), capture=True), _WIRE_START + " capture=1"
        )
        with self.assertRaises(MotionTestRequestError):
            build_start_motion_test_command(request(), capture=1)

    def test_complete_profile_has_deterministic_wire_encoding(self) -> None:
        step = request()
        self.assertEqual(step.duration_ms, 120)
        self.assertEqual(build_start_motion_test_command(step), _WIRE_START)

    def test_missing_profile_and_other_profile_types_rejected(self) -> None:
        values = request().model_dump()
        del values["profile"]
        with self.assertRaises(ValidationError):
            MotionStepRequest.model_validate(values)
        for profile in ("RAMP", "step", "", None):
            with self.subTest(profile=profile), self.assertRaises(ValidationError):
                request(profile=profile)

    def test_invalid_references_durations_and_extra_fields(self) -> None:
        invalid = (
            {"velocity": True},
            {"velocity": "0.1"},
            {"steering": float("inf")},
            {"steering": float("nan")},
            {"velocity": 1e100},
            {"baseline_ms": -1},
            {"excitation_ms": 0},
            {"excitation_ms": 0x100000000},
            {"recovery_ms": 1.5},
            {"baseline_ms": True},
            {"baseline_ms": 0x7FFFFFFF},
            {"ramp_up_ms": 50},
        )
        for values in invalid:
            with self.subTest(values=values), self.assertRaises(ValidationError):
                request(**values)

    def test_float32_precision_and_nonzero_underflow(self) -> None:
        for value in (0.1, -(2.0**-126), 2.0**-126, 1.234567891):
            with self.subTest(value=value):
                command = build_start_motion_test_command(request(velocity=value))
                token = command.split("velocity=")[1].split()[0]
                self.assertEqual(struct.pack("!f", float(token)), struct.pack("!f", value))
        with self.assertRaises(MotionTestRequestError):
            build_start_motion_test_command(request(velocity=1e-100))
        with self.assertRaises(MotionTestRequestError):
            build_start_motion_test_command(request(steering=2.0**-149))

    def test_unchecked_model_copy_cannot_bypass_wire_validation(self) -> None:
        forged = request().model_copy(update={"profile": "STEP\nABORT_MOTION_TEST"})
        with self.assertRaises(MotionTestRequestError):
            build_start_motion_test_command(forged)

    def test_result_invariants(self) -> None:
        for outcome in (
            MotionTestActionOutcome.REJECTED,
            MotionTestActionOutcome.COMMAND_UNCERTAIN,
        ):
            with self.subTest(outcome=outcome), self.assertRaises(ValidationError):
                MotionTestActionResult(action=MotionTestAction.START, outcome=outcome)
        with self.assertRaises(ValidationError):
            MotionTestActionResult(
                action=MotionTestAction.START,
                outcome=MotionTestActionOutcome.ACKNOWLEDGED,
                error_reason="INVALID_STATE",
            )


class MotionTestServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.transport = AsyncMock(spec=Transport)
        self.service = MotionTestService(self.transport, timeout_s=2.5)
        self.commands = parse_command_registry(_COMMANDS)
        self.registry = parse_record_schema_registry(metadata())

    def response(self, name: str, *records: str, error: str | None = None) -> None:
        self.transport.execute.return_value = TransactionResponse(
            records, TerminalResponse(name, len(records), error)
        )

    async def test_start_acknowledges_admission_only(self) -> None:
        self.response("START_MOTION_TEST")
        result = await self.service.start(request(), self.commands, self.registry)
        self.assertEqual(result.action, MotionTestAction.START)
        self.assertEqual(result.outcome, MotionTestActionOutcome.ACKNOWLEDGED)
        self.transport.execute.assert_awaited_once_with(_WIRE_START, timeout_s=2.5)
        self.transport.open.assert_not_awaited()
        self.transport.close.assert_not_awaited()

    async def test_known_atomic_rejections_are_not_acknowledgements(self) -> None:
        for error in ("NOT_AVAILABLE", "INVALID_STATE", "INVALID_VALUE", "INVALID_ARGUMENTS"):
            with self.subTest(error=error):
                self.transport.execute.reset_mock()
                self.response("START_MOTION_TEST", error=error)
                result = await self.service.start(request(), self.commands, self.registry)
                self.assertEqual(result.outcome, MotionTestActionOutcome.REJECTED)
                self.assertEqual(result.error_reason, error)
                self.transport.execute.assert_awaited_once_with(_WIRE_START, timeout_s=2.5)

    async def test_unexpected_completed_responses_have_uncertain_outcome(self) -> None:
        for response in (
            TransactionResponse(("extra",), TerminalResponse("START_MOTION_TEST", 1)),
            TransactionResponse((), TerminalResponse("START_MOTION_TEST", 1)),
            TransactionResponse((), TerminalResponse("ABORT_MOTION_TEST", 0)),
            TransactionResponse((), TerminalResponse("START_MOTION_TEST", 0, "INTERNAL_ERROR")),
        ):
            with self.subTest(response=response):
                self.transport.execute.reset_mock()
                self.transport.execute.return_value = response
                result = await self.service.start(request(), self.commands, self.registry)
                self.assertEqual(result.outcome, MotionTestActionOutcome.COMMAND_UNCERTAIN)
                self.transport.execute.assert_awaited_once()

    async def test_timeout_and_connection_failures_remain_transport_failures(self) -> None:
        for error in (
            TransportTimeoutError("No terminal"),
            TransportConnectionError("Disconnected"),
            TransportCommunicationError("Write failed"),
            TransportSynchronizationError("Lost framing"),
        ):
            with self.subTest(error=error):
                self.transport.execute.reset_mock()
                self.transport.execute.side_effect = error
                with self.assertRaises(MotionTestOutcomeUnknown) as raised:
                    await self.service.start(request(), self.commands, self.registry)
                self.assertEqual(raised.exception.action, MotionTestAction.START)
                self.assertIs(raised.exception.__cause__, error)
                self.transport.execute.assert_awaited_once()

    async def test_lost_ack_after_simulated_execution_is_not_retried(self) -> None:
        observed = []

        def respond(command: str) -> list[str]:
            observed.append(command)
            # Simulation: the device accepted START, but its terminal was lost.
            return []

        transport = ReplayTransport(respond)
        await transport.open()
        self.addAsyncCleanup(transport.close)
        service = MotionTestService(transport, timeout_s=0.02)
        with self.assertRaises(MotionTestOutcomeUnknown):
            await service.start(request(), self.commands, self.registry)
        self.assertEqual(observed, [_WIRE_START])

    async def test_busy_and_cancellation_propagate_without_retry(self) -> None:
        for error in (TransportBusyError("Queue full"), asyncio.CancelledError()):
            with self.subTest(error=error):
                self.transport.execute.reset_mock()
                self.transport.execute.side_effect = error
                with self.assertRaises(type(error)):
                    await self.service.start(request(), self.commands, self.registry)
                self.transport.execute.assert_awaited_once()

    async def test_start_requires_status_start_and_abort_signatures(self) -> None:
        for index in (1, 2, 3):
            with self.subTest(index=index):
                commands = parse_command_registry(
                    tuple(record for i, record in enumerate(_COMMANDS) if i != index)
                )
                with self.assertRaises(ProtocolError):
                    await self.service.start(request(), commands, self.registry)
        commands = parse_command_registry(
            tuple(
                record.replace("STATE_CHANGING,NAMED_PARAMETERS", "READ_ONLY,NONE")
                for record in _COMMANDS
            )
        )
        with self.assertRaises(ProtocolError):
            await self.service.start(request(), commands, self.registry)
        self.transport.execute.assert_not_awaited()

    async def test_invalid_request_is_rejected_before_io(self) -> None:
        with self.assertRaises(MotionTestRequestError):
            await self.service.start(request(velocity=1e-100), self.commands, self.registry)
        self.transport.execute.assert_not_awaited()

    async def test_abort_does_not_require_status_or_start_support(self) -> None:
        commands = parse_command_registry((_COMMANDS[0], _COMMANDS[3]))
        self.response("ABORT_MOTION_TEST")
        result = await self.service.abort(commands)
        self.assertEqual(result.action, MotionTestAction.ABORT)
        self.assertEqual(result.outcome, MotionTestActionOutcome.ACKNOWLEDGED)
        self.transport.execute.assert_awaited_once_with("ABORT_MOTION_TEST", timeout_s=2.5)

    async def test_lost_abort_ack_is_also_uncertain(self) -> None:
        self.transport.execute.side_effect = TransportTimeoutError("No terminal")
        with self.assertRaises(MotionTestOutcomeUnknown) as raised:
            await self.service.abort(self.commands)
        self.assertEqual(raised.exception.action, MotionTestAction.ABORT)
        self.transport.execute.assert_awaited_once_with("ABORT_MOTION_TEST", timeout_s=2.5)

    async def test_status_uses_discovered_field_order_and_symbolic_names(self) -> None:
        registry = parse_record_schema_registry(metadata(reversed_fields=True, code_offset=10))
        self.response("GET_MOTION_TEST_STATUS", "M,1,500,100,25,12,13,10,12")
        status = await self.service.read(self.commands, registry)
        self.assertEqual(status.selection.value, "TEST")
        self.assertEqual(status.state.value, "ABORTED")
        self.assertEqual(status.abort_reason.value, "PERMISSION_LOST")
        self.assertEqual(status.last_command_owner.value, "NONE")
        self.assertEqual(status.elapsed_ms, 25)
        self.assertEqual(status.duration_ms, 100)
        self.assertEqual(status.max_duration_ms, 500)
        self.transport.execute.assert_awaited_once_with("GET_MOTION_TEST_STATUS", timeout_s=2.5)

    async def test_disabled_status_and_historical_owner(self) -> None:
        self.response("GET_MOTION_TEST_STATUS", "M,1,1,0,0,0,0,0,0")
        status = await self.service.read(self.commands, self.registry)
        self.assertEqual(status.max_duration_ms, 0)
        self.assertEqual(status.state.value, "IDLE")
        # An abort or selection change can precede the next control cycle.
        self.response("GET_MOTION_TEST_STATUS", "M,1,1,2,3,2,25,100,500")
        status = await self.service.read(self.commands, self.registry)
        self.assertEqual(status.last_command_owner.value, "LOCAL_TEST")

    async def test_invalid_status_never_returns_an_observation(self) -> None:
        for raw in (
            "M,1,1,0,9,0,0,0,0",
            "M,1,1,0,0,0,0,100,500",
            "M,1,2,2,1,0,100,100,500",
            "M,1,2,0,2,0,25,100,500",
            "M,1,2,0,3,0,25,100,500",
            "M,1,2,0,3,2,101,100,500",
            "M,1,2,0,3,2,25,100,50",
            "M,2,2,0,3,2,25,100,500",
        ):
            with self.subTest(raw=raw):
                self.response("GET_MOTION_TEST_STATUS", raw)
                with self.assertRaises(ProtocolError):
                    await self.service.read(self.commands, self.registry)

    async def test_status_requires_one_record_and_a_successful_terminal(self) -> None:
        raw = "M,1,1,0,0,0,0,0,0"
        for records in ((), (raw, raw)):
            with self.subTest(records=records):
                self.response("GET_MOTION_TEST_STATUS", *records)
                with self.assertRaises(ProtocolError):
                    await self.service.read(self.commands, self.registry)
        self.response("GET_MOTION_TEST_STATUS", raw, error="INTERNAL_ERROR")
        with self.assertRaises(TransportCommandError):
            await self.service.read(self.commands, self.registry)

    async def test_incompatible_schema_prevents_status_and_start_io(self) -> None:
        for records in (
            [
                record.replace("duration_ms,UINT32,ms", "duration_ms,UINT32,s")
                for record in metadata()
            ],
            [record.replace(",PERMISSION_LOST", ",OTHER_REASON") for record in metadata()],
            [record.replace("selection,UINT8,-", "selection,UINT16,-") for record in metadata()],
        ):
            with self.subTest(records=records):
                registry = parse_record_schema_registry(records)
                with self.assertRaises(ProtocolError):
                    await self.service.read(self.commands, registry)
                with self.assertRaises(ProtocolError):
                    await self.service.start(request(), self.commands, registry)
        self.transport.execute.assert_not_awaited()


class _MotionSessionDevice:
    """Minimal test-only device whose experiment survives a logical reconnect."""

    def __init__(self) -> None:
        self.commands = (
            *_COMMANDS,
            "CMD,1,GET_FIRMWARE_INFO,SYSTEM,READ_ONLY,NONE",
            "CMD,1,GET_RECORD_SCHEMAS,SYSTEM,READ_ONLY,NONE",
        )
        self.status = "M,1,2,0,0,0,0,0,500"
        self.status_error: str | None = None
        self.start_reply = ("OK START_MOTION_TEST 0",)
        self.accept_start = True
        self.calls: list[str] = []

    def respond(self, command: str) -> tuple[str, ...]:
        self.calls.append(command)
        if command == "GET_FIRMWARE_INFO":
            return (
                "FW_INFO,1,TARI,NUCLEO_G474RE,motion-test-fixture,1,0",
                "OK GET_FIRMWARE_INFO 1",
            )
        if command == "GET_COMMANDS":
            return (*self.commands, f"OK GET_COMMANDS {len(self.commands)}")
        if command == "GET_RECORD_SCHEMAS":
            records = metadata()
            return (*records, f"OK GET_RECORD_SCHEMAS {len(records)}")
        if command == "GET_MOTION_TEST_STATUS":
            if self.status_error is not None:
                return (f"ERROR GET_MOTION_TEST_STATUS {self.status_error} 0",)
            return (self.status, "OK GET_MOTION_TEST_STATUS 1")
        if command == _WIRE_START:
            if self.accept_start:
                self.status = "M,1,2,2,1,0,0,120,500"
            return self.start_reply
        if command == "ABORT_MOTION_TEST":
            if self.status == "M,1,2,2,1,0,0,120,500":
                self.status = "M,1,2,2,3,1,20,120,500"
            return ("OK ABORT_MOTION_TEST 0",)
        raise AssertionError(f"Unexpected test fixture command: {command}")

    def connect_transport(self) -> ReplayTransport:
        return ReplayTransport(self.respond)


class MotionTestSessionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.manager = SessionManager(timeout_s=0.1)
        self.device = _MotionSessionDevice()
        self.addAsyncCleanup(self.manager.disconnect)
        self.transport = self.device.connect_transport()
        view = await self.manager.connect(self.transport)
        self.assertEqual(view.state, SessionState.READY)
        self.assertEqual(
            self.device.calls, ["GET_FIRMWARE_INFO", "GET_COMMANDS", "GET_RECORD_SCHEMAS"]
        )
        self.device.calls.clear()

    async def _reconnect(self) -> None:
        await self.manager.disconnect()
        self.device.calls.clear()
        self.transport = self.device.connect_transport()
        view = await self.manager.connect(self.transport)
        self.assertEqual(view.state, SessionState.READY)
        expected = ["GET_FIRMWARE_INFO", "GET_COMMANDS"]
        if any(",GET_RECORD_SCHEMAS," in record for record in self.device.commands):
            expected.append("GET_RECORD_SCHEMAS")
        self.assertEqual(self.device.calls, expected)
        self.device.calls.clear()

    async def test_start_preflights_once_then_sends_once(self) -> None:
        result = await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(result.outcome, MotionTestActionOutcome.ACKNOWLEDGED)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START])
        # No automatic status read or second start.
        self.device.calls.clear()
        status = await self.manager.get_motion_test_status(session_id=1)
        self.assertEqual(status.state.value, "RUNNING")
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS"])

    async def test_capture_requires_confirmation_and_capture_aware_metadata_before_io(self) -> None:
        with self.assertRaises(MotionTestRequestError):
            await self.manager.start_motion_test(request(), session_id=1, capture=True)
        with self.assertRaisesRegex(SessionOperationError, "capture is not supported"):
            await self.manager.start_motion_test(
                request(), session_id=1, capture=True, confirm_discard=True
            )
        self.assertEqual(self.device.calls, [])

    async def test_preflight_denies_running_wrong_selection_disabled_and_oversized(self) -> None:
        for raw, error in (
            ("M,1,2,2,1,0,0,120,500", SessionOperationError),
            ("M,1,1,0,0,0,0,0,500", SessionOperationError),
            ("M,1,0,0,0,0,0,0,500", SessionOperationError),
            ("M,1,2,0,0,0,0,0,0", SessionOperationError),
            ("M,1,2,0,0,0,0,0,119", MotionTestRequestError),
        ):
            with self.subTest(raw=raw):
                self.device.calls.clear()
                self.device.status = raw
                with self.assertRaises(error):
                    await self.manager.start_motion_test(request(), session_id=1)
                self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS"])
                self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_status_observation_is_not_a_cached_start_permission(self) -> None:
        status = await self.manager.get_motion_test_status(session_id=1)
        self.assertEqual(status.state.value, "IDLE")
        self.device.status = "M,1,2,2,1,0,0,120,500"
        with self.assertRaises(SessionOperationError):
            await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", "GET_MOTION_TEST_STATUS"])

    async def test_preflight_rejects_invalid_status_or_device_error_without_starting(self) -> None:
        self.device.status = "M,1,2,0,0,0,0,100,500"
        with self.assertRaises(ProtocolError):
            await self.manager.start_motion_test(request(), session_id=1)
        self.device.status_error = "INTERNAL_ERROR"
        with self.assertRaises(TransportCommandError):
            await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", "GET_MOTION_TEST_STATUS"])
        self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_preflight_timeout_invalidates_session_and_never_sends_start(self) -> None:
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == "GET_MOTION_TEST_STATUS":
                self.device.calls.append(command)
                raise TransportTimeoutError("Lost status response")
            return await original(command, timeout_s=timeout_s)

        with patch.object(self.transport, "execute", side_effect=execute):
            with self.assertRaises(TransportTimeoutError):
                await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS"])

    async def test_firmware_can_reject_after_valid_preflight(self) -> None:
        self.device.accept_start = False
        self.device.start_reply = ("ERROR START_MOTION_TEST INVALID_STATE 0",)
        result = await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(result.outcome, MotionTestActionOutcome.REJECTED)
        self.assertEqual(result.error_reason, "INVALID_STATE")
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START])
        self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_uncertain_completed_response_requires_new_nonrunning_observation(self) -> None:
        self.device.start_reply = ("unexpected", "OK START_MOTION_TEST 1")
        result = await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(result.outcome, MotionTestActionOutcome.COMMAND_UNCERTAIN)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START])
        with self.assertRaises(SessionOperationError):
            await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(self.device.calls.count(_WIRE_START), 1)
        self.device.status = "M,1,2,0,2,0,120,120,500"
        self.device.start_reply = ("OK START_MOTION_TEST 0",)
        self.device.calls.clear()
        result = await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(result.outcome, MotionTestActionOutcome.ACKNOWLEDGED)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START])

    async def test_lost_start_ack_and_reconnect_do_not_restart_running_experiment(self) -> None:
        self.device.start_reply = ()
        with self.assertRaises(MotionTestOutcomeUnknown):
            await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(self.manager.view.state, SessionState.FAILED)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START])

        # Reconnect to the same simulated device, not a new experiment state.
        await self._reconnect()
        with self.assertRaises(SessionOperationError):
            await self.manager.start_motion_test(request(), session_id=1)
        self.assertEqual(self.device.calls, [])
        with self.assertRaises(SessionOperationError):
            await self.manager.start_motion_test(request(), session_id=2)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS"])

        result = await self.manager.abort_motion_test(session_id=2)
        self.assertEqual(result.outcome, MotionTestActionOutcome.ACKNOWLEDGED)
        self.assertEqual(self.device.calls[-1], "ABORT_MOTION_TEST")
        self.device.start_reply = ("OK START_MOTION_TEST 0",)
        self.device.calls.clear()
        result = await self.manager.start_motion_test(request(), session_id=2)
        self.assertEqual(result.outcome, MotionTestActionOutcome.ACKNOWLEDGED)
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START])

    async def test_abort_works_without_record_decoding(self) -> None:
        self.device.commands = tuple(
            record for record in self.device.commands if ",GET_RECORD_SCHEMAS," not in record
        )
        await self._reconnect()
        self.assertFalse(self.manager.view.is_capability_available(Capability.RECORD_DECODING))
        with self.assertRaises(SessionOperationError):
            await self.manager.start_motion_test(request(), session_id=2)
        with self.assertRaises(SessionOperationError):
            await self.manager.get_motion_test_status(session_id=2)
        result = await self.manager.abort_motion_test(session_id=2)
        self.assertEqual(result.outcome, MotionTestActionOutcome.ACKNOWLEDGED)
        self.assertEqual(self.device.calls, ["ABORT_MOTION_TEST"])

    async def test_missing_abort_signature_prevents_start_without_preflight(self) -> None:
        self.device.commands = tuple(
            record for record in self.device.commands if ",ABORT_MOTION_TEST," not in record
        )
        await self._reconnect()
        with self.assertRaises(SessionOperationError):
            await self.manager.start_motion_test(request(), session_id=2)
        with self.assertRaises(SessionOperationError):
            await self.manager.abort_motion_test(session_id=2)
        self.assertEqual(self.device.calls, [])

    async def test_invalid_request_session_and_generic_mutations_never_send(self) -> None:
        with self.assertRaises(MotionTestRequestError):
            await self.manager.start_motion_test(request(velocity=1e-100), session_id=1)
        for session_id in (False, 0, 2):
            with self.subTest(session_id=session_id):
                with self.assertRaises(SessionOperationError):
                    await self.manager.start_motion_test(request(), session_id=session_id)
                with self.assertRaises(SessionOperationError):
                    await self.manager.abort_motion_test(session_id=session_id)
                with self.assertRaises(SessionOperationError):
                    await self.manager.get_motion_test_status(session_id=session_id)
        for command in ("START_MOTION_TEST", "ABORT_MOTION_TEST"):
            with self.subTest(command=command), self.assertRaises(CommandDeniedError):
                await self.manager.execute_debug_command(command, session_id=1)
        self.assertEqual(self.device.calls, [])
        self.assertEqual(self.manager.view.state, SessionState.READY)

    async def test_exclusive_preflight_and_generation_fence(self) -> None:
        entered = asyncio.Event()
        release = asyncio.Event()
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            response = await original(command, timeout_s=timeout_s)
            if command == "GET_MOTION_TEST_STATUS":
                entered.set()
                await release.wait()
            return response

        with patch.object(self.transport, "execute", side_effect=execute):
            task = asyncio.create_task(self.manager.start_motion_test(request(), session_id=1))
            disconnect = None
            try:
                await asyncio.wait_for(entered.wait(), timeout=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.start_motion_test(request(), session_id=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.get_motion_test_status(session_id=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.abort_motion_test(session_id=1)
                with self.assertRaises(SessionOperationError):
                    await self.manager.execute_debug_command("GET_COMMANDS", session_id=1)
                disconnect = asyncio.create_task(self.manager.disconnect())
                await asyncio.sleep(0)
                self.assertEqual(self.manager.view.state, SessionState.DISCONNECTED)
            finally:
                release.set()
                with self.assertRaises(SessionOperationError):
                    await task
                if disconnect is not None:
                    await disconnect
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS"])


_SESSION_PATH = "/api/v1/session"
_MOTION_PATH = f"{_SESSION_PATH}/motion-test"
_START_BODY = {"session_id": 1, "config": request().model_dump(mode="json")}


class MotionTestApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.device = _MotionSessionDevice()
        self.transport = self.device.connect_transport()
        self.client = self.enterContext(TestClient(create_app(lambda: self.transport)))
        self.assertEqual(self.client.post(f"{_SESSION_PATH}/connect").status_code, 200)
        self.device.calls.clear()

    def status(self, session_id: int = 1) -> Response:
        return self.client.get(f"{_MOTION_PATH}/status", params={"session_id": session_id})

    def start(self) -> Response:
        return self.client.post(f"{_MOTION_PATH}/start", json=_START_BODY)

    def abort(self, session_id: int = 1) -> Response:
        return self.client.post(f"{_MOTION_PATH}/abort", json={"session_id": session_id})

    def test_status_and_acknowledgements_are_separate_responses(self) -> None:
        response = self.status()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.json()["session_id"], 1)
        self.assertEqual(response.json()["status"]["state"], "IDLE")
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS"])

        response = self.start()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["session_id"], 1)
        result = response.json()["result"]
        self.assertEqual(result["action"], "START_MOTION_TEST")
        self.assertEqual(result["outcome"], "ACKNOWLEDGED")
        self.assertNotIn("status", result)
        self.assertEqual(
            self.device.calls, ["GET_MOTION_TEST_STATUS", "GET_MOTION_TEST_STATUS", _WIRE_START]
        )
        self.assertEqual(self.status().json()["status"]["state"], "RUNNING")

        response = self.abort()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["action"], "ABORT_MOTION_TEST")
        self.assertEqual(response.json()["result"]["outcome"], "ACKNOWLEDGED")
        self.assertEqual(self.device.calls[-1], "ABORT_MOTION_TEST")
        self.assertEqual(self.status().json()["status"]["state"], "ABORTED")

    def test_invalid_bodies_and_query_ids_never_reach_transport(self) -> None:
        config = _START_BODY["config"]
        invalid = (
            {},
            {"session_id": 1},
            {**_START_BODY, "session_id": True},
            {**_START_BODY, "session_id": "1"},
            {**_START_BODY, "command": "START_MOTION_TEST"},
            {**_START_BODY, "config": {**config, "profile": "RAMP"}},
            {**_START_BODY, "config": {**config, "velocity": "0.1"}},
            {**_START_BODY, "config": {**config, "excitation_ms": 0}},
            {**_START_BODY, "config": {**config, "extra": 1}},
            {**_START_BODY, "config": {**config, "velocity": 1e-100}},
            {**_START_BODY, "config": {k: v for k, v in config.items() if k != "profile"}},
        )
        for body in invalid:
            with self.subTest(body=body):
                response = self.client.post(f"{_MOTION_PATH}/start", json=body)
                self.assertEqual(response.status_code, 422)
                self.assertIsInstance(response.json()["detail"], list)
        for body in ({"session_id": True}, {"session_id": "1"}, {"session_id": 1, "extra": 1}):
            with self.subTest(body=body):
                self.assertEqual(
                    self.client.post(f"{_MOTION_PATH}/abort", json=body).status_code, 422
                )
        for suffix in (
            "",
            "?session_id=0",
            "?session_id=-1",
            "?session_id=true",
            "?session_id=1.5",
        ):
            with self.subTest(suffix=suffix):
                self.assertEqual(self.client.get(f"{_MOTION_PATH}/status{suffix}").status_code, 422)
        self.assertEqual(self.device.calls, [])

    def test_session_conflict_and_generic_mutations_perform_no_io(self) -> None:
        responses = (
            self.status(2),
            self.client.post(f"{_MOTION_PATH}/start", json={**_START_BODY, "session_id": 2}),
            self.abort(2),
        )
        for response in responses:
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()["detail"]["kind"], "SESSION_CONFLICT")
        for command in ("START_MOTION_TEST", "ABORT_MOTION_TEST"):
            response = self.client.post(
                f"{_SESSION_PATH}/commands/execute", json={"session_id": 1, "command": command}
            )
            self.assertEqual(response.status_code, 403)
        self.assertEqual(self.device.calls, [])

    def test_oversized_profile_is_a_semantic_validation_error(self) -> None:
        self.device.status = "M,1,2,0,0,0,0,0,119"
        response = self.start()
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["detail"][0]["loc"], ["body", "config"])
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS"])
        self.assertEqual(self.client.get(_SESSION_PATH).json()["state"], "READY")

    def test_device_rejection_is_a_completed_action_result(self) -> None:
        self.device.accept_start = False
        self.device.start_reply = ("ERROR START_MOTION_TEST INVALID_STATE 0",)
        response = self.start()
        self.assertEqual(response.status_code, 200)
        result = response.json()["result"]
        self.assertEqual(result["outcome"], "REJECTED")
        self.assertEqual(result["error_reason"], "INVALID_STATE")
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START])

    def test_uncertain_completed_response_is_not_reported_as_success(self) -> None:
        self.device.start_reply = ("unexpected", "OK START_MOTION_TEST 1")
        response = self.start()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["result"]["outcome"], "COMMAND_UNCERTAIN")
        self.assertEqual(self.start().status_code, 409)
        self.assertEqual(
            self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START, "GET_MOTION_TEST_STATUS"]
        )

    def test_invalid_preflight_reports_status_unavailable_without_start(self) -> None:
        self.device.status = "M,1,2,0,0,0,0,100,500"
        response = self.start()
        self.assertEqual(response.status_code, 502)
        detail = response.json()["detail"]
        self.assertEqual(detail["kind"], "STATUS_UNAVAILABLE")
        self.assertIn("START not submitted", detail["message"])
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS"])
        self.assertEqual(self.client.get(_SESSION_PATH).json()["state"], "READY")

    def test_preflight_timeout_is_not_an_unknown_start_outcome(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportTimeoutError("Lost status")
        ) as mocked:
            response = self.start()
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["detail"]["kind"], "STATUS_UNAVAILABLE")
        mocked.assert_awaited_once_with("GET_MOTION_TEST_STATUS", timeout_s=3.0)
        self.assertEqual(self.client.get(_SESSION_PATH).json()["state"], "FAILED")

    def test_start_timeout_after_submission_is_unknown_and_invalidates_session(self) -> None:
        original = self.transport.execute

        async def execute(command: str, *, timeout_s: float) -> TransactionResponse:
            if command == _WIRE_START:
                self.device.respond(command)
                raise TransportTimeoutError("Lost start terminal")
            return await original(command, timeout_s=timeout_s)

        with patch.object(self.transport, "execute", side_effect=execute):
            response = self.start()
        self.assertEqual(response.status_code, 504)
        self.assertEqual(response.json()["detail"]["kind"], "COMMAND_OUTCOME_UNKNOWN")
        self.assertEqual(self.device.calls, ["GET_MOTION_TEST_STATUS", _WIRE_START])
        self.assertEqual(self.client.get(_SESSION_PATH).json()["state"], "FAILED")

    def test_abort_communication_failure_is_also_unknown(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportCommunicationError("Link lost")
        ) as mocked:
            response = self.abort()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"]["kind"], "COMMAND_OUTCOME_UNKNOWN")
        mocked.assert_awaited_once_with("ABORT_MOTION_TEST", timeout_s=3.0)
        self.assertEqual(self.client.get(_SESSION_PATH).json()["state"], "FAILED")

    def test_busy_is_distinct_from_an_unknown_outcome(self) -> None:
        with patch.object(
            self.transport, "execute", side_effect=TransportBusyError("Queue full")
        ) as mocked:
            response = self.abort()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["detail"]["kind"], "NOT_ADMITTED")
        mocked.assert_awaited_once()
        self.assertEqual(self.client.get(_SESSION_PATH).json()["state"], "READY")

    def test_default_demo_does_not_expose_motion_actions(self) -> None:
        transport = create_demo_transport()
        with TestClient(create_app(lambda: transport)) as client:
            self.assertEqual(client.post(f"{_SESSION_PATH}/connect").status_code, 200)
            with patch.object(transport, "execute", wraps=transport.execute) as mocked:
                self.assertEqual(client.get(f"{_MOTION_PATH}/status?session_id=1").status_code, 409)
                self.assertEqual(
                    client.post(f"{_MOTION_PATH}/start", json=_START_BODY).status_code, 409
                )
                self.assertEqual(
                    client.post(f"{_MOTION_PATH}/abort", json={"session_id": 1}).status_code, 409
                )
                mocked.assert_not_awaited()

    def test_openapi_has_typed_error_responses_and_explicit_profile_discriminator(self) -> None:
        schema = self.client.get("/openapi.json").json()
        status = schema["paths"][f"{_MOTION_PATH}/status"]["get"]
        self.assertEqual(status["parameters"][0]["name"], "session_id")
        self.assertTrue(status["parameters"][0]["required"])
        for route, method in (("status", "get"), ("start", "post"), ("abort", "post")):
            operation = schema["paths"][f"{_MOTION_PATH}/{route}"][method]
            for code in ("409", "502", "503", "504"):
                self.assertEqual(
                    operation["responses"][code]["content"]["application/json"]["schema"]["$ref"],
                    "#/components/schemas/MotionTestErrorResponse",
                )
        profile = schema["components"]["schemas"]["MotionStepRequest"]
        self.assertEqual(profile["properties"]["profile"]["const"], "STEP")
        self.assertIn("profile", profile["required"])
