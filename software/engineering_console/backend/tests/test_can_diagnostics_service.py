"""Tests for the CAN diagnostics application service."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from tari_engineering.models.can_stats import CanStatsSnapshot, TelemetryRequest
from tari_engineering.protocol.errors import ProtocolError
from tari_engineering.services.can_diagnostics import CanDiagnosticsService
from tari_engineering.transport.base import Transport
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


@pytest.fixture
def records() -> list[str]:
    """Load a snapshot recorded from the STM32."""
    return (Path(__file__).parent / "data" / "can_stats_v1_real.csv").read_text().splitlines()


@pytest.mark.asyncio
@pytest.mark.parametrize("timeout_s", [None, 0.5])
async def test_get_stats_contract(records: list[str], timeout_s: float | None) -> None:
    transport = AsyncMock(spec=Transport)
    transport.execute.return_value = TransactionResponse(
        tuple(records), TerminalResponse("GET_CAN_STATS", len(records))
    )
    service = (
        CanDiagnosticsService(transport)
        if timeout_s is None
        else CanDiagnosticsService(transport, timeout_s=timeout_s)
    )

    snapshot = await service.get_stats()

    assert isinstance(snapshot, CanStatsSnapshot)
    assert snapshot.format_version == 1
    assert snapshot.timestamp_us == 1476874414
    assert snapshot.driver.tx_queued_count == 357403
    assert tuple(request.request_id for request in snapshot.requests) == tuple(TelemetryRequest)
    transport.execute.assert_awaited_once_with(
        "GET_CAN_STATS", timeout_s=3.0 if timeout_s is None else timeout_s
    )
    transport.open.assert_not_awaited()
    transport.close.assert_not_awaited()


@pytest.mark.parametrize("timeout_s", [0.0, -1.0, float("nan"), float("inf"), -float("inf")])
def test_invalid_timeout(timeout_s: float) -> None:
    with pytest.raises(ValueError, match="timeout_s must be finite and positive"):
        CanDiagnosticsService(AsyncMock(spec=Transport), timeout_s=timeout_s)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error_type",
    [
        TransportBusyError,
        TransportCommunicationError,
        TransportConnectionError,
        TransportSynchronizationError,
        TransportTimeoutError,
    ],
)
async def test_transport_error_propagates(error_type: type[Exception]) -> None:
    transport = AsyncMock(spec=Transport)
    error = error_type("Injected failure")
    transport.execute.side_effect = error

    with pytest.raises(error_type) as exc_info:
        await CanDiagnosticsService(transport).get_stats()

    assert exc_info.value is error
    transport.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_cancellation_propagates() -> None:
    transport = AsyncMock(spec=Transport)
    transport.execute.side_effect = asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        await CanDiagnosticsService(transport).get_stats()

    transport.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_invalid_protocol_response(records: list[str]) -> None:
    transport = AsyncMock(spec=Transport)
    transport.execute.return_value = TransactionResponse(
        ("INVALID", *records[1:]), TerminalResponse("GET_CAN_STATS", len(records))
    )

    with pytest.raises(ProtocolError):
        await CanDiagnosticsService(transport).get_stats()

    transport.execute.assert_awaited_once()


@pytest.mark.asyncio
async def test_replay_concurrent_requests(records: list[str]) -> None:
    transport = ReplayTransport({"GET_CAN_STATS": [*records, "OK GET_CAN_STATS 7"]})
    service = CanDiagnosticsService(transport)
    await transport.open()
    try:
        first, second = await asyncio.gather(service.get_stats(), service.get_stats())
        assert first == second
        assert first is not second
        assert first.timestamp_us == 1476874414
    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_replay_closed(records: list[str]) -> None:
    transport = ReplayTransport({"GET_CAN_STATS": [*records, "OK GET_CAN_STATS 7"]})
    with pytest.raises(TransportConnectionError):
        await CanDiagnosticsService(transport).get_stats()


@pytest.mark.asyncio
async def test_replay_incomplete_response(records: list[str]) -> None:
    transport = ReplayTransport({"GET_CAN_STATS": records[:-1]})
    await transport.open()
    try:
        with pytest.raises(TransportTimeoutError):
            await CanDiagnosticsService(transport, timeout_s=0.05).get_stats()
    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_device_error_preserves_partial_response() -> None:
    transport = ReplayTransport(
        {"GET_CAN_STATS": ["PARTIAL", "ERROR GET_CAN_STATS INTERNAL_ERROR 1"]}
    )
    await transport.open()
    try:
        with pytest.raises(TransportCommandError) as exc_info:
            await CanDiagnosticsService(transport).get_stats()
        assert exc_info.value.response.records == ("PARTIAL",)
        assert exc_info.value.response.terminal.error_reason == "INTERNAL_ERROR"
    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_valid_terminal_with_incomplete_snapshot(records: list[str]) -> None:
    transport = ReplayTransport({"GET_CAN_STATS": [*records[:-1], "OK GET_CAN_STATS 6"]})
    await transport.open()
    try:
        with pytest.raises(ProtocolError):
            await CanDiagnosticsService(transport).get_stats()
    finally:
        await transport.close()
