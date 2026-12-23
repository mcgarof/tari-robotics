"""Tests for one-shot writes and authoritative read-back outcomes."""

import asyncio
import unittest
from unittest.mock import AsyncMock, call

from tari_engineering.models.control_parameters import (
    ParameterUpdate,
    ParameterUpdateRequest,
)
from tari_engineering.models.parameter_tuning import (
    ParameterReadbackComplete,
    ParameterReadbackFailed,
    ParameterTuningResult,
    ParameterWriteRejected,
    ParameterWriteUncertain,
    ReadbackFailureKind,
)
from tari_engineering.protocol.control_parameters_parser import parse_parameter_registry
from tari_engineering.protocol.parameter_update import ParameterUpdateError
from tari_engineering.services.parameter_tuning import ParameterTuningService
from tari_engineering.transport.base import Transport
from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommunicationError,
    TransportTimeoutError,
)
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.response import TransactionResponse
from tari_engineering.transport.terminal import TerminalResponse

COMMAND = "SET_PARAMS maxTorque=7"
ACK = TransactionResponse((), TerminalResponse("SET_PARAMS", 0))
OBSERVED = "PARAMS maxTorque=6.500000 kpBalance=2.000000"


class ParameterTuningTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.registry = parse_parameter_registry(
            [
                "PARAM_DESC,1,maxTorque,FLOAT32,Nm,5,EXCLUSIVE,0,NONE,-",
                "PARAM_DESC,1,kpBalance,FLOAT32,Nm/rad,0,NONE,-,NONE,-",
            ]
        )
        self.request = ParameterUpdateRequest(
            updates=(ParameterUpdate(name="maxTorque", value=7.0),)
        )
        self.transport = AsyncMock(spec=Transport)
        self.service = ParameterTuningService(self.transport, timeout_s=1.5)

    async def apply(self) -> ParameterTuningResult:
        return await self.service.apply(self.request, self.registry)

    def assert_write_then_read(self) -> None:
        self.assertEqual(
            self.transport.execute.await_args_list,
            [call(COMMAND, timeout_s=1.5), call("GET_PARAMS", timeout_s=1.5)],
        )
        self.transport.open.assert_not_awaited()
        self.transport.close.assert_not_awaited()

    async def test_complete_readback_returns_observed_not_requested_values(self) -> None:
        transport = ReplayTransport(
            {COMMAND: ["OK SET_PARAMS 0"], "GET_PARAMS": [OBSERVED, "OK GET_PARAMS 1"]}
        )
        await transport.open()
        self.addAsyncCleanup(transport.close)
        result = await ParameterTuningService(transport).apply(self.request, self.registry)
        self.assertIsInstance(result, ParameterReadbackComplete)
        assert isinstance(result, ParameterReadbackComplete)
        torque = result.snapshot.current.find("maxTorque")
        assert torque is not None
        self.assertEqual(torque.value, 6.5)
        self.assertEqual(result.snapshot.registry, self.registry)

    async def test_successful_write_and_read_have_exact_order_and_no_retry(self) -> None:
        self.transport.execute.side_effect = [
            ACK,
            TransactionResponse((OBSERVED,), TerminalResponse("GET_PARAMS", 1)),
        ]
        self.assertIsInstance(await self.apply(), ParameterReadbackComplete)
        self.assert_write_then_read()

    async def test_invalid_request_never_reaches_transport(self) -> None:
        request = ParameterUpdateRequest(updates=(ParameterUpdate(name="maxTorque", value=0.0),))
        with self.assertRaises(ParameterUpdateError):
            await self.service.apply(request, self.registry)
        self.transport.execute.assert_not_awaited()

    async def test_known_atomic_rejections_do_not_trigger_readback(self) -> None:
        for reason in ("INVALID_ARGUMENTS", "INVALID_STATE", "INVALID_VALUE"):
            with self.subTest(reason=reason):
                self.transport.reset_mock()
                response = TransactionResponse((), TerminalResponse("SET_PARAMS", 0, reason))
                self.transport.execute.return_value = response
                result = await self.apply()
                self.assertEqual(result, ParameterWriteRejected(response))
                self.transport.execute.assert_awaited_once_with(COMMAND, timeout_s=1.5)

    async def test_unrecognized_rejection_is_uncertain_not_atomic(self) -> None:
        response = TransactionResponse((), TerminalResponse("SET_PARAMS", 0, "INTERNAL_ERROR"))
        self.transport.execute.return_value = response
        result = await self.apply()
        self.assertIsInstance(result, ParameterWriteUncertain)
        self.transport.execute.assert_awaited_once_with(COMMAND, timeout_s=1.5)

    async def test_unexpected_write_records_are_uncertain(self) -> None:
        for reason in (None, "INVALID_VALUE"):
            with self.subTest(reason=reason):
                self.transport.reset_mock()
                self.transport.execute.return_value = TransactionResponse(
                    ("unexpected",), TerminalResponse("SET_PARAMS", 1, reason)
                )
                self.assertIsInstance(await self.apply(), ParameterWriteUncertain)
                self.transport.execute.assert_awaited_once_with(COMMAND, timeout_s=1.5)

    async def test_busy_before_write_is_not_a_readback_failure(self) -> None:
        self.transport.execute.side_effect = TransportBusyError("queue full")
        with self.assertRaises(TransportBusyError):
            await self.apply()
        self.transport.execute.assert_awaited_once_with(COMMAND, timeout_s=1.5)

    async def test_readback_busy_preserves_acknowledged_write(self) -> None:
        self.transport.execute.side_effect = [ACK, TransportBusyError("queue full")]
        result = await self.apply()
        self.assertEqual(
            result, ParameterReadbackFailed(ACK, ReadbackFailureKind.BUSY, "queue full")
        )
        self.assert_write_then_read()

    async def test_readback_device_error_preserves_acknowledged_write(self) -> None:
        self.transport.execute.side_effect = [
            ACK,
            TransactionResponse((), TerminalResponse("GET_PARAMS", 0, "INTERNAL_ERROR")),
        ]
        result = await self.apply()
        assert isinstance(result, ParameterReadbackFailed)
        self.assertEqual(result.kind, ReadbackFailureKind.DEVICE_ERROR)
        self.assertEqual(result.write_response, ACK)
        self.assert_write_then_read()

    async def test_malformed_or_incomplete_readback_is_local_protocol_error(self) -> None:
        for records in (
            ("invalid payload",),
            ("PARAMS maxTorque=7.000000",),
            ("PARAMS maxTorque=7.000000 unknown=1.000000",),
        ):
            with self.subTest(records=records):
                self.transport.reset_mock()
                self.transport.execute.side_effect = [
                    ACK,
                    TransactionResponse(records, TerminalResponse("GET_PARAMS", len(records))),
                ]
                result = await self.apply()
                assert isinstance(result, ParameterReadbackFailed)
                self.assertEqual(result.kind, ReadbackFailureKind.PROTOCOL_ERROR)
                self.assert_write_then_read()

    async def test_fatal_transport_errors_propagate_without_retry(self) -> None:
        for error_type in (TransportTimeoutError, TransportCommunicationError):
            for after_ack in (False, True):
                with self.subTest(error_type=error_type, after_ack=after_ack):
                    self.transport.reset_mock()
                    failure = error_type("failure")
                    self.transport.execute.side_effect = [ACK, failure] if after_ack else [failure]
                    with self.assertRaises(error_type) as caught:
                        await self.apply()
                    self.assertIs(caught.exception, failure)
                    if after_ack:
                        self.assert_write_then_read()
                    else:
                        self.transport.execute.assert_awaited_once_with(COMMAND, timeout_s=1.5)
                    self.transport.close.assert_not_awaited()

    async def test_cancellation_after_ack_propagates_without_retry(self) -> None:
        self.transport.execute.side_effect = [ACK, asyncio.CancelledError()]
        with self.assertRaises(asyncio.CancelledError):
            await self.apply()
        self.assert_write_then_read()

    def test_invalid_timeout_is_rejected(self) -> None:
        for timeout_s in (0.0, -1.0, float("inf"), float("nan")):
            with self.subTest(timeout_s=timeout_s), self.assertRaises(ValueError):
                ParameterTuningService(self.transport, timeout_s=timeout_s)
