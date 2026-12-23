"""Tests for the asynchronous serial transport."""

import asyncio
import threading
from collections.abc import AsyncIterator, Callable

import pytest
import pytest_asyncio
import serial

from tari_engineering.transport.errors import (
    TransportBusyError,
    TransportCommunicationError,
    TransportConnectionError,
    TransportSynchronizationError,
    TransportTimeoutError,
)
from tari_engineering.transport.events import LiveEvent, LiveEventsLost
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.serial_config import SerialConfig
from tari_engineering.transport.serial_port import SerialPort
from tari_engineering.transport.serial_transport import SerialTransport
from tari_engineering.transport.state import TransportState
from tests.fakes.fake_serial_port import FakeSerialPort


class FakeSerialFactory:
    """Create and track fake serial connections."""

    def __init__(self) -> None:
        self.ports: list[FakeSerialPort] = []
        self.on_write: Callable[[bytes], bytes] | None = None

    def __call__(self, config: SerialConfig) -> SerialPort:
        """Create a new fake connection owned by the worker."""
        port = FakeSerialPort(on_write=self.on_write)
        port.timeout = config.read_timeout_s
        port.write_timeout = config.write_timeout_s
        port.bind_owner()

        self.ports.append(port)

        return port


@pytest.fixture
def serial_factory() -> FakeSerialFactory:
    """Provide a fresh fake serial factory."""
    return FakeSerialFactory()


@pytest_asyncio.fixture
async def transport(
    serial_factory: FakeSerialFactory,
) -> AsyncIterator[SerialTransport]:
    """Provide a transport and guarantee lifecycle cleanup."""
    instance = SerialTransport(
        SerialConfig(
            port="fake",
            worker_poll_interval_s=0.01,
        ),
        serial_factory=serial_factory,
    )

    try:
        yield instance
    finally:
        await instance.close()


async def wait_for_queue_size(
    transport: SerialTransport,
    expected_size: int,
    timeout_s: float = 1.0,
) -> None:
    """Wait until the pending request queue reaches the expected size."""
    async with asyncio.timeout(timeout_s):
        while transport._request_queue.qsize() != expected_size:
            await asyncio.sleep(0.001)


async def wait_for_transport_state(
    transport: SerialTransport,
    expected_state: TransportState,
    timeout_s: float = 1.0,
) -> None:
    """Wait until the transport reaches the expected state."""
    async with asyncio.timeout(timeout_s):
        while transport.state is not expected_state:
            await asyncio.sleep(0.001)


@pytest.mark.asyncio
async def test_initial_state(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    assert transport.state is TransportState.CLOSED
    assert not transport.requires_resynchronization
    assert not serial_factory.ports


@pytest.mark.asyncio
async def test_open(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    assert transport.state is TransportState.READY
    assert not transport.requires_resynchronization
    assert len(serial_factory.ports) == 1
    assert not serial_factory.ports[0].closed_event.is_set()


@pytest.mark.asyncio
async def test_close(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    await transport.close()

    assert transport.state is TransportState.CLOSED
    assert port.closed_event.is_set()
    assert not transport.requires_resynchronization


@pytest.mark.asyncio
async def test_open_is_idempotent(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()
    await transport.open()

    assert transport.state is TransportState.READY
    assert len(serial_factory.ports) == 1


@pytest.mark.asyncio
async def test_close_is_idempotent(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.close()

    assert transport.state is TransportState.CLOSED
    assert not serial_factory.ports

    await transport.open()
    await transport.close()
    await transport.close()

    assert transport.state is TransportState.CLOSED
    assert len(serial_factory.ports) == 1
    assert serial_factory.ports[0].closed_event.is_set()


@pytest.mark.asyncio
async def test_reopen_after_normal_close(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()
    first_port = serial_factory.ports[0]

    await transport.close()
    await transport.open()

    assert transport.state is TransportState.READY
    assert len(serial_factory.ports) == 2

    second_port = serial_factory.ports[1]

    assert second_port is not first_port
    assert first_port.closed_event.is_set()
    assert not second_port.closed_event.is_set()
    assert not transport.requires_resynchronization


@pytest.mark.asyncio
async def test_open_failure() -> None:
    def failing_factory(config: SerialConfig) -> SerialPort:
        raise serial.SerialException("Simulated open failure")

    transport = SerialTransport(
        SerialConfig(port="fake"),
        serial_factory=failing_factory,
    )

    try:
        with pytest.raises(TransportConnectionError) as exc_info:
            await transport.open()

        assert isinstance(
            exc_info.value.__cause__,
            serial.SerialException,
        )

        assert transport.state is TransportState.FAILED
        assert transport.requires_resynchronization

        await transport.close()

        assert transport.state is TransportState.CLOSED
        assert transport.requires_resynchronization

        with pytest.raises(TransportSynchronizationError):
            await transport.open()

    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_execute_single_line(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    serial_factory.on_write = lambda data: b"DATA\nOK TEST 1\n"

    await transport.open()

    records = await transport.execute(
        "TEST",
        timeout_s=1.0,
    )

    assert list(records.records) == ["DATA"]
    assert serial_factory.ports[0].writes == (b"TEST\n",)
    assert transport.state is TransportState.READY
    assert not transport.requires_resynchronization


@pytest.mark.asyncio
async def test_execute_multiple_lines(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    serial_factory.on_write = lambda data: b"FIRST,123\nSECOND,456\nTHIRD,789\nOK TEST 3\n"

    await transport.open()

    records = await transport.execute(
        "TEST",
        timeout_s=1.0,
    )

    assert list(records.records) == [
        "FIRST,123",
        "SECOND,456",
        "THIRD,789",
    ]
    assert serial_factory.ports[0].writes == (b"TEST\n",)
    assert transport.state is TransportState.READY


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        b"DATA\n",
        b"DATA\r\n",
        b"DATA,123\n",
        b"DATA,123\r\n",
    ],
)
async def test_execute_line_terminators(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
    response: bytes,
) -> None:
    serial_factory.on_write = lambda data: (
        response + (b"OK TEST 1\r\n" if response.endswith(b"\r\n") else b"OK TEST 1\n")
    )

    await transport.open()

    records = await transport.execute(
        "TEST",
        timeout_s=1.0,
    )

    assert list(records.records) == [response.decode("ascii").rstrip("\r\n")]
    assert transport.state is TransportState.READY


@pytest.mark.asyncio
async def test_execute_sequential_commands(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    responses = {
        b"FIRST\n": b"RESULT,1\nOK FIRST 1\n",
        b"SECOND\n": b"RESULT,2\nOK SECOND 1\n",
        b"THIRD\n": b"RESULT,3\nOK THIRD 1\n",
    }

    serial_factory.on_write = responses.__getitem__

    await transport.open()

    for index, command in enumerate(
        ("FIRST", "SECOND", "THIRD"),
        start=1,
    ):
        records = await transport.execute(
            command,
            timeout_s=1.0,
        )

        assert list(records.records) == [f"RESULT,{index}"]

    assert serial_factory.ports[0].writes == (
        b"FIRST\n",
        b"SECOND\n",
        b"THIRD\n",
    )
    assert len(serial_factory.ports) == 1
    assert transport.state is TransportState.READY
    assert not transport.requires_resynchronization


@pytest.mark.asyncio
async def test_execute_fragmented_response(
    serial_factory: FakeSerialFactory,
) -> None:
    serial_factory.on_write = lambda data: b"ABC\nDEFGHI\nJKL\nOK TEST 3\n"

    transport = SerialTransport(
        SerialConfig(
            port="fake",
            max_line_bytes=12,
            worker_poll_interval_s=0.01,
        ),
        serial_factory=serial_factory,
    )

    try:
        await transport.open()

        records = await transport.execute(
            "TEST",
            timeout_s=1.0,
        )

        assert list(records.records) == ["ABC", "DEFGHI", "JKL"]
        assert transport.state is TransportState.READY

    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_execute_no_response(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    with pytest.raises(TransportTimeoutError):
        await transport.execute(
            "TEST",
            timeout_s=0.2,
        )

    assert await asyncio.to_thread(
        port.closed_event.wait,
        2.0,
    )

    assert port.writes == (b"TEST\n",)
    assert transport.state is TransportState.DESYNCHRONIZED
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_execute_incomplete_response(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    serial_factory.on_write = lambda data: b"FIRST\nSECOND\n"

    await transport.open()

    port = serial_factory.ports[0]

    with pytest.raises(TransportTimeoutError):
        await transport.execute(
            "TEST",
            timeout_s=0.2,
        )

    assert await asyncio.to_thread(
        port.closed_event.wait,
        2.0,
    )

    assert port.writes == (b"TEST\n",)
    assert transport.state is TransportState.DESYNCHRONIZED
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_execute_rejected_after_timeout(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    with pytest.raises(TransportTimeoutError):
        await transport.execute(
            "FIRST",
            timeout_s=0.2,
        )

    assert await asyncio.to_thread(
        port.closed_event.wait,
        2.0,
    )

    with pytest.raises(TransportSynchronizationError):
        await transport.execute(
            "SECOND",
            timeout_s=1.0,
        )

    assert port.writes == (b"FIRST\n",)
    assert transport.state is TransportState.DESYNCHRONIZED
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_reopen_rejected_after_timeout(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    with pytest.raises(TransportTimeoutError):
        await transport.execute(
            "TEST",
            timeout_s=0.2,
        )

    assert await asyncio.to_thread(
        port.closed_event.wait,
        2.0,
    )

    await transport.close()

    assert transport.state is TransportState.CLOSED
    assert transport.requires_resynchronization

    with pytest.raises(TransportSynchronizationError):
        await transport.open()

    assert len(serial_factory.ports) == 1
    assert transport.state is TransportState.CLOSED
    assert transport.requires_resynchronization


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        pytest.param(b"\n", id="empty-record"),
        pytest.param(b"\r\n", id="empty-crlf-record"),
        pytest.param(b"OK\xff\n", id="non-ascii"),
        pytest.param(b"OK\x00\n", id="null-character"),
        pytest.param(b"OK\t123\n", id="control-character"),
        pytest.param(b"OK TEST 0\nEXTRA\n", id="extra-record"),
    ],
)
async def test_execute_invalid_response(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
    response: bytes,
) -> None:
    serial_factory.on_write = lambda data: response

    await transport.open()

    port = serial_factory.ports[0]

    with pytest.raises(TransportCommunicationError):
        await transport.execute(
            "TEST",
            timeout_s=1.0,
        )

    assert await asyncio.to_thread(
        port.closed_event.wait,
        2.0,
    )

    assert port.writes == (b"TEST\n",)
    assert transport.state is TransportState.DESYNCHRONIZED
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_execute_oversized_response(
    serial_factory: FakeSerialFactory,
) -> None:
    serial_factory.on_write = lambda data: b"123456789\n"

    transport = SerialTransport(
        SerialConfig(
            port="fake",
            max_line_bytes=8,
            worker_poll_interval_s=0.01,
        ),
        serial_factory=serial_factory,
    )

    try:
        await transport.open()

        port = serial_factory.ports[0]

        with pytest.raises(TransportCommunicationError):
            await transport.execute(
                "TEST",
                timeout_s=1.0,
            )

        assert await asyncio.to_thread(
            port.closed_event.wait,
            2.0,
        )

        assert transport.state is TransportState.DESYNCHRONIZED
        assert transport.requires_resynchronization

    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_execute_concurrent_commands(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    tasks: list[asyncio.Task[list[str]]] = []

    try:
        first = asyncio.create_task(
            transport.execute(
                "FIRST",
                timeout_s=5.0,
            )
        )
        tasks.append(first)

        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        second = asyncio.create_task(
            transport.execute(
                "SECOND",
                timeout_s=5.0,
            )
        )
        tasks.append(second)

        await wait_for_queue_size(transport, 1)

        assert port.writes == (b"FIRST\n",)

        # Inject only part of the first response.
        port.inject_rx(b"FIRST,1\n")

        assert not first.done()
        assert port.writes == (b"FIRST\n",)

        # Complete the first transaction.
        port.inject_rx(b"FIRST,2\nOK FIRST 2\n")

        assert list((await first).records) == ["FIRST,1", "FIRST,2"]

        # Wait until the second command has been transmitted.
        async with asyncio.timeout(1.0):
            while len(port.writes) < 2:
                await asyncio.sleep(0.001)

        assert port.writes == (
            b"FIRST\n",
            b"SECOND\n",
        )

        port.inject_rx(b"SECOND,1\nOK SECOND 1\n")

        assert list((await second).records) == ["SECOND,1"]
        assert transport.state is TransportState.READY
        assert not transport.requires_resynchronization

    finally:
        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_execute_queue_full(
    serial_factory: FakeSerialFactory,
) -> None:
    transport = SerialTransport(
        SerialConfig(
            port="fake",
            queue_capacity=1,
            worker_poll_interval_s=0.01,
        ),
        serial_factory=serial_factory,
    )

    tasks: list[asyncio.Task[list[str]]] = []

    try:
        await transport.open()

        port = serial_factory.ports[0]

        first = asyncio.create_task(
            transport.execute(
                "FIRST",
                timeout_s=5.0,
            )
        )
        tasks.append(first)

        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        second = asyncio.create_task(
            transport.execute(
                "SECOND",
                timeout_s=5.0,
            )
        )
        tasks.append(second)

        await wait_for_queue_size(transport, 1)

        with pytest.raises(TransportBusyError):
            await transport.execute(
                "THIRD",
                timeout_s=1.0,
            )

        assert port.writes == (b"FIRST\n",)
        assert transport.state is TransportState.READY

        port.inject_rx(b"RESULT,1\nOK FIRST 1\n")

        assert list((await first).records) == ["RESULT,1"]

        async with asyncio.timeout(1.0):
            while len(port.writes) < 2:
                await asyncio.sleep(0.001)

        port.inject_rx(b"RESULT,2\nOK SECOND 1\n")

        assert list((await second).records) == ["RESULT,2"]

        assert port.writes == (
            b"FIRST\n",
            b"SECOND\n",
        )

        assert transport.state is TransportState.READY
        assert not transport.requires_resynchronization

    finally:
        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )

        await transport.close()


@pytest.mark.asyncio
async def test_execute_timeout_while_queued(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    tasks: list[asyncio.Task[list[str]]] = []

    try:
        first = asyncio.create_task(
            transport.execute(
                "FIRST",
                timeout_s=5.0,
            )
        )
        tasks.append(first)

        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        with pytest.raises(TransportTimeoutError):
            await transport.execute(
                "SECOND",
                timeout_s=0.2,
            )

        assert port.writes == (b"FIRST\n",)
        assert transport.state is TransportState.READY
        assert not transport.requires_resynchronization

        # Complete the active transaction.
        port.inject_rx(b"RESULT,1\nOK FIRST 1\n")

        assert list((await first).records) == ["RESULT,1"]

        # Submit another valid transaction.
        third = asyncio.create_task(
            transport.execute(
                "THIRD",
                timeout_s=5.0,
            )
        )
        tasks.append(third)

        async with asyncio.timeout(1.0):
            while len(port.writes) < 2:
                await asyncio.sleep(0.001)

        # The expired request must never reach the serial port.
        assert port.writes == (
            b"FIRST\n",
            b"THIRD\n",
        )

        port.inject_rx(b"RESULT,3\nOK THIRD 1\n")

        assert list((await third).records) == ["RESULT,3"]
        assert transport.state is TransportState.READY
        assert not transport.requires_resynchronization

    finally:
        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_cancel_queued_request(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    tasks: list[asyncio.Task[list[str]]] = []

    try:
        first = asyncio.create_task(
            transport.execute(
                "FIRST",
                timeout_s=5.0,
            )
        )
        tasks.append(first)

        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        second = asyncio.create_task(
            transport.execute(
                "SECOND",
                timeout_s=5.0,
            )
        )
        tasks.append(second)

        await wait_for_queue_size(transport, 1)

        second.cancel()

        with pytest.raises(asyncio.CancelledError):
            await second

        assert second.cancelled()
        assert port.writes == (b"FIRST\n",)

        # Complete the active transaction.
        port.inject_rx(b"RESULT,1\nOK FIRST 1\n")

        assert list((await first).records) == ["RESULT,1"]

        third = asyncio.create_task(
            transport.execute(
                "THIRD",
                timeout_s=5.0,
            )
        )
        tasks.append(third)

        async with asyncio.timeout(1.0):
            while len(port.writes) < 2:
                await asyncio.sleep(0.001)

        assert port.writes == (
            b"FIRST\n",
            b"THIRD\n",
        )

        port.inject_rx(b"RESULT,3\nOK THIRD 1\n")

        assert list((await third).records) == ["RESULT,3"]

        assert transport.state is TransportState.READY
        assert not transport.requires_resynchronization

    finally:
        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_cancel_active_request(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    tasks: list[asyncio.Task[list[str]]] = []

    try:
        first = asyncio.create_task(
            transport.execute(
                "FIRST",
                timeout_s=5.0,
            )
        )
        tasks.append(first)

        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        first.cancel()

        with pytest.raises(asyncio.CancelledError):
            await first

        assert first.cancelled()

        second = asyncio.create_task(
            transport.execute(
                "SECOND",
                timeout_s=5.0,
            )
        )
        tasks.append(second)

        await wait_for_queue_size(transport, 1)

        # The cancelled transaction still owns the serial channel.
        assert port.writes == (b"FIRST\n",)

        # Complete the response of the cancelled request.
        port.inject_rx(b"FIRST,1\nFIRST,2\nOK FIRST 2\n")

        async with asyncio.timeout(1.0):
            while len(port.writes) < 2:
                await asyncio.sleep(0.001)

        assert port.writes == (
            b"FIRST\n",
            b"SECOND\n",
        )

        port.inject_rx(b"SECOND,1\nOK SECOND 1\n")

        assert list((await second).records) == ["SECOND,1"]
        assert first.cancelled()

        assert transport.state is TransportState.READY
        assert not transport.requires_resynchronization

    finally:
        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_cancel_active_request_then_timeout(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    task = asyncio.create_task(
        transport.execute(
            "FIRST",
            timeout_s=1.0,
        )
    )

    try:
        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        task.cancel()

        with pytest.raises(asyncio.CancelledError):
            await task

        assert task.cancelled()

        # Provide an incomplete response.
        port.inject_rx(b"FIRST,1\n")

        assert await asyncio.to_thread(
            port.closed_event.wait,
            2.0,
        )

        assert transport.state is TransportState.DESYNCHRONIZED
        assert transport.requires_resynchronization

        with pytest.raises(TransportSynchronizationError):
            await transport.execute(
                "SECOND",
                timeout_s=1.0,
            )

        assert port.writes == (b"FIRST\n",)

    finally:
        if not task.done():
            task.cancel()

        await asyncio.gather(
            task,
            return_exceptions=True,
        )


@pytest.mark.asyncio
async def test_close_during_active_request(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    request_task = asyncio.create_task(
        transport.execute(
            "FIRST",
            timeout_s=5.0,
        )
    )

    close_task: asyncio.Task[None] | None = None

    try:
        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        close_task = asyncio.create_task(transport.close())

        await wait_for_transport_state(
            transport,
            TransportState.CLOSING,
        )

        assert not close_task.done()
        assert not port.closed_event.is_set()

        # Reject new requests during shutdown.
        with pytest.raises(TransportConnectionError):
            await transport.execute(
                "SECOND",
                timeout_s=1.0,
            )

        assert port.writes == (b"FIRST\n",)

        # Allow the active transaction to complete.
        port.inject_rx(b"RESULT,1\nOK FIRST 1\n")

        assert list((await request_task).records) == ["RESULT,1"]

        await close_task

        assert transport.state is TransportState.CLOSED
        assert port.closed_event.is_set()
        assert not transport.requires_resynchronization

    finally:
        if not request_task.done():
            request_task.cancel()

        await asyncio.gather(
            request_task,
            return_exceptions=True,
        )

        if close_task is not None:
            await asyncio.gather(
                close_task,
                return_exceptions=True,
            )


@pytest.mark.asyncio
async def test_close_with_pending_requests(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    tasks: list[asyncio.Task[list[str]]] = []
    close_task: asyncio.Task[None] | None = None

    try:
        first = asyncio.create_task(
            transport.execute(
                "FIRST",
                timeout_s=5.0,
            )
        )
        tasks.append(first)

        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        second = asyncio.create_task(
            transport.execute(
                "SECOND",
                timeout_s=5.0,
            )
        )
        tasks.append(second)

        third = asyncio.create_task(
            transport.execute(
                "THIRD",
                timeout_s=5.0,
            )
        )
        tasks.append(third)

        await wait_for_queue_size(transport, 2)

        close_task = asyncio.create_task(transport.close())

        await wait_for_transport_state(
            transport,
            TransportState.CLOSING,
        )

        assert port.writes == (b"FIRST\n",)

        # Complete only the active transaction.
        port.inject_rx(b"RESULT,1\nOK FIRST 1\n")

        assert list((await first).records) == ["RESULT,1"]

        with pytest.raises(TransportConnectionError):
            await second

        with pytest.raises(TransportConnectionError):
            await third

        await close_task

        assert port.writes == (b"FIRST\n",)
        assert transport.state is TransportState.CLOSED
        assert port.closed_event.is_set()
        assert not transport.requires_resynchronization

        assert transport._request_queue.empty()

    finally:
        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )

        if close_task is not None:
            await asyncio.gather(
                close_task,
                return_exceptions=True,
            )


@pytest.mark.asyncio
async def test_close_during_active_request_timeout(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    tasks: list[asyncio.Task[list[str]]] = []
    close_task: asyncio.Task[None] | None = None

    try:
        first = asyncio.create_task(
            transport.execute(
                "FIRST",
                timeout_s=2.0,
            )
        )
        tasks.append(first)

        assert await asyncio.to_thread(
            port.write_event.wait,
            1.0,
        )

        second = asyncio.create_task(
            transport.execute(
                "SECOND",
                timeout_s=5.0,
            )
        )
        tasks.append(second)

        await wait_for_queue_size(transport, 1)

        close_task = asyncio.create_task(transport.close())

        await wait_for_transport_state(
            transport,
            TransportState.CLOSING,
        )

        # Do not provide a response to the active request.
        with pytest.raises(TransportTimeoutError):
            await first

        with pytest.raises(TransportSynchronizationError):
            await second

        await close_task

        assert transport.state is TransportState.CLOSED
        assert port.closed_event.is_set()
        assert transport.requires_resynchronization

        assert port.writes == (b"FIRST\n",)

        # Closing the port does not restore synchronization.
        with pytest.raises(TransportSynchronizationError):
            await transport.open()

        assert len(serial_factory.ports) == 1

    finally:
        for task in tasks:
            if not task.done():
                task.cancel()

        await asyncio.gather(
            *tasks,
            return_exceptions=True,
        )

        if close_task is not None:
            await asyncio.gather(
                close_task,
                return_exceptions=True,
            )


@pytest.mark.asyncio
async def test_concurrent_close(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()

    port = serial_factory.ports[0]

    await asyncio.gather(
        transport.close(),
        transport.close(),
    )

    assert transport.state is TransportState.CLOSED
    assert port.closed_event.is_set()
    assert not transport.requires_resynchronization
    assert len(serial_factory.ports) == 1

    assert transport._worker is None


@pytest.mark.asyncio
async def test_execute_rejects_pending_rx_data(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()
    port = serial_factory.ports[0]
    port.inject_rx(b"STALE\n")

    with pytest.raises((TransportCommunicationError, TransportSynchronizationError)):
        await transport.execute("TEST", timeout_s=1.0)

    assert await asyncio.to_thread(port.closed_event.wait, 2.0)
    assert not port.writes
    assert transport.state is TransportState.DESYNCHRONIZED
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_execute_rejects_extra_data_in_next_chunk(
    serial_factory: FakeSerialFactory,
) -> None:
    serial_factory.on_write = lambda data: b"OK TEST 0\nEXTRA\n"
    transport = SerialTransport(
        SerialConfig(
            port="fake",
            max_line_bytes=10,
            worker_poll_interval_s=0.01,
        ),
        serial_factory=serial_factory,
    )

    try:
        await transport.open()
        port = serial_factory.ports[0]

        with pytest.raises(TransportCommunicationError):
            await transport.execute("TEST", timeout_s=1.0)

        assert await asyncio.to_thread(port.closed_event.wait, 2.0)
        assert port.writes == (b"TEST\n",)
        assert transport.state is TransportState.DESYNCHRONIZED
        assert transport.requires_resynchronization
    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_open_startup_timeout(serial_factory: FakeSerialFactory) -> None:
    release = threading.Event()

    def blocked_factory(config: SerialConfig) -> SerialPort:
        if not release.wait(5.0):
            raise RuntimeError("Test factory was not released")
        return serial_factory(config)

    transport = SerialTransport(
        SerialConfig(port="fake", startup_timeout_s=0.1),
        serial_factory=blocked_factory,
    )
    try:
        with pytest.raises(TransportTimeoutError):
            await transport.open()
        assert transport.state is TransportState.FAILED
        assert transport.requires_resynchronization
    finally:
        release.set()
        await transport.close()

    assert transport.state is TransportState.CLOSED
    assert serial_factory.ports[0].closed_event.is_set()
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_cancel_close_then_retry(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()
    port = serial_factory.ports[0]
    request = asyncio.create_task(transport.execute("FIRST", timeout_s=5.0))
    closing: asyncio.Task[None] | None = None
    try:
        assert await asyncio.to_thread(port.write_event.wait, 1.0)
        closing = asyncio.create_task(transport.close())
        await wait_for_transport_state(transport, TransportState.CLOSING)
        closing.cancel()
        with pytest.raises(asyncio.CancelledError):
            await closing
        assert transport.state is TransportState.CLOSING
        assert transport._worker is not None
        port.inject_rx(b"DATA\nOK FIRST 1\n")
        assert list((await request).records) == ["DATA"]
        await transport.close()
        assert transport.state is TransportState.CLOSED
        assert transport._worker is None
        assert port.closed_event.is_set()
        assert not transport.requires_resynchronization
    finally:
        request.cancel()
        if closing is not None:
            closing.cancel()
            await asyncio.gather(closing, return_exceptions=True)
        await asyncio.gather(request, return_exceptions=True)
        await transport.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fault", "expected_error"),
    [
        ("partial-write", TransportCommunicationError),
        ("write-timeout", TransportTimeoutError),
        ("write-disconnect", TransportCommunicationError),
        ("read-disconnect", TransportCommunicationError),
    ],
)
async def test_serial_io_failure(
    fault: str,
    expected_error: type[Exception],
) -> None:
    class FaultyPort(FakeSerialPort):
        def write(self, data: bytes) -> int:
            if fault == "partial-write":
                return super().write(data[:1])
            if fault == "write-timeout":
                raise serial.SerialTimeoutException("Simulated write timeout")
            if fault == "write-disconnect":
                raise serial.SerialException("Simulated write disconnect")
            return super().write(data)

        def read(self, size: int = 1) -> bytes:
            if fault == "read-disconnect":
                raise serial.SerialException("Simulated read disconnect")
            return super().read(size)

    port = FaultyPort()

    def factory(config: SerialConfig) -> SerialPort:
        port.bind_owner()
        return port

    transport = SerialTransport(SerialConfig(port="fake"), serial_factory=factory)
    try:
        await transport.open()
        with pytest.raises(expected_error):
            await transport.execute("TEST", timeout_s=1.0)

        assert await asyncio.to_thread(port.closed_event.wait, 2.0)
        assert transport.state is TransportState.DESYNCHRONIZED
        assert transport.requires_resynchronization
        if fault == "partial-write":
            assert port.writes == (b"T",)
        elif fault == "read-disconnect":
            assert port.writes == (b"TEST\n",)

        with pytest.raises(TransportSynchronizationError):
            await transport.execute("NEXT", timeout_s=1.0)
    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_serial_close_failure() -> None:
    class FaultyPort(FakeSerialPort):
        def close(self) -> None:
            super().close()
            raise serial.SerialException("Simulated close failure")

    port = FaultyPort()

    def factory(config: SerialConfig) -> SerialPort:
        port.bind_owner()
        return port

    transport = SerialTransport(SerialConfig(port="fake"), serial_factory=factory)
    await transport.open()
    with pytest.raises(TransportConnectionError) as exc_info:
        await transport.close()

    assert isinstance(exc_info.value.__cause__, serial.SerialException)
    assert transport.state is TransportState.FAILED
    assert transport.requires_resynchronization
    assert transport._worker is None
    assert port.closed_event.is_set()


@pytest.mark.asyncio
async def test_shutdown_timeout() -> None:
    release_close = threading.Event()
    close_started = threading.Event()

    class BlockingClosePort(FakeSerialPort):
        def close(self) -> None:
            close_started.set()
            release_close.wait()
            super().close()

    port = BlockingClosePort()

    def factory(config: SerialConfig) -> SerialPort:
        port.bind_owner()
        return port

    transport = SerialTransport(
        SerialConfig(
            port="fake",
            worker_poll_interval_s=0.01,
            shutdown_timeout_s=0.2,
        ),
        serial_factory=factory,
    )
    try:
        await transport.open()
        with pytest.raises(TransportTimeoutError):
            await transport.close()

        assert close_started.is_set()
        assert transport.state is TransportState.CLOSING
        assert transport._worker is not None
        assert transport._worker.is_alive()
        assert not port.closed_event.is_set()
        with pytest.raises(TransportConnectionError):
            await transport.execute("TEST", timeout_s=1.0)
    finally:
        release_close.set()
        assert await asyncio.to_thread(port.closed_event.wait, 2.0)
        await transport.close()

    assert transport.state is TransportState.CLOSED
    assert transport._worker is None
    assert not transport.requires_resynchronization


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("command", "timeout_s"),
    [
        ("   ", 1.0),
        ("é", 1.0),
        ("TEST\t", 1.0),
        ("TEST", 0.0),
        ("TEST", float("inf")),
    ],
)
async def test_transport_validation_consistency(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
    command: str,
    timeout_s: float,
) -> None:
    replay = ReplayTransport({command: ["DATA"]})
    await transport.open()
    await replay.open()
    try:
        for instance in (transport, replay):
            with pytest.raises(ValueError):
                await instance.execute(command, timeout_s=timeout_s)
        assert not serial_factory.ports[0].writes
        assert transport.state is TransportState.READY
    finally:
        await replay.close()


@pytest.mark.asyncio
async def test_terminal_transaction_variable_records(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    responses = {
        b"GET_PARAMS\n": b"PARAMS kpBalance=1\nOK GET_PARAMS 1\n",
        b"DUMP_EVENTS\n": b"E,1,1\nL,1,2\nOK DUMP_EVENTS 2\n",
        b"EVENTS_OFF\n": b"OK EVENTS_OFF 0\n",
    }
    serial_factory.on_write = responses.__getitem__
    await transport.open()

    for command, expected in (
        ("GET_PARAMS", ("PARAMS kpBalance=1",)),
        ("DUMP_EVENTS", ("E,1,1", "L,1,2")),
        ("EVENTS_OFF", ()),
    ):
        result = await transport.execute(command, timeout_s=1.0)
        assert result.records == expected
        assert result.terminal.ok

    assert not transport.requires_resynchronization


@pytest.mark.asyncio
async def test_terminal_error_preserves_synchronization(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    responses = {
        b"DUMP_FAST\n": b"F,1,1\nERROR DUMP_FAST INTERNAL_ERROR 1\n",
        b"GET_PARAMS\n": b"PARAMS kpBalance=1\nOK GET_PARAMS 1\n",
    }
    serial_factory.on_write = responses.__getitem__
    await transport.open()

    result = await transport.execute("DUMP_FAST", timeout_s=1.0)
    assert result.records == ("F,1,1",)
    assert result.terminal.error_reason == "INTERNAL_ERROR"
    assert transport.state is TransportState.READY
    assert not transport.requires_resynchronization

    result = await transport.execute("GET_PARAMS", timeout_s=1.0)
    assert result.terminal.ok


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        b"OK WRONG 0\n",
        b"OK GET_PARAMS 1\n",
        b"ERROR GET_PARAMS INTERNAL_ERROR 1\n",
        b"OK GET_PARAMS\n",
        b"OK GET_PARAMS 0\nEXTRA\n",
        b"OK GET_PARAMS 0\nOK GET_PARAMS 0\n",
        b"EVENT E,2,1,1,0,1\nOK GET_PARAMS 0\n",
        b"\xff\n",
        b"X" * 1024 + b"\n",
    ],
)
async def test_terminal_protocol_failure(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
    response: bytes,
) -> None:
    serial_factory.on_write = lambda data: response
    await transport.open()

    with pytest.raises(TransportCommunicationError):
        await transport.execute("GET_PARAMS", timeout_s=1.0)

    assert transport.state is TransportState.DESYNCHRONIZED
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_terminal_missing_times_out(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    serial_factory.on_write = lambda data: b"PARAMS kpBalance=1\n"
    await transport.open()
    with pytest.raises(TransportTimeoutError):
        await transport.execute("GET_PARAMS", timeout_s=0.1)
    await wait_for_transport_state(transport, TransportState.DESYNCHRONIZED)
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_terminal_fragmented_and_cancelled(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
) -> None:
    await transport.open()
    port = serial_factory.ports[0]

    first = asyncio.create_task(transport.execute("FIRST", timeout_s=2.0))
    second = None
    try:
        assert await asyncio.to_thread(port.write_event.wait, 1.0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first

        second = asyncio.create_task(transport.execute("SECOND", timeout_s=2.0))
        await wait_for_queue_size(transport, 1)
        port.inject_rx(b"DATA\nOK FIR")
        await asyncio.sleep(0.02)
        assert port.writes == (b"FIRST\n",)
        port.inject_rx(b"ST 1\n")

        async with asyncio.timeout(1.0):
            while len(port.writes) < 2:
                await asyncio.sleep(0.001)
        port.inject_rx(b"OK SECOND 0\r\n")
        result = await second
        assert result.terminal.ok
        assert not transport.requires_resynchronization
    finally:
        if not first.done():
            first.cancel()
        if second is not None and not second.done():
            second.cancel()
        tasks = [first]
        if second is not None:
            tasks.append(second)
        await asyncio.gather(*tasks, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["", " GET_PARAMS", "UNKNOWN", "X" * 33])
async def test_terminal_invalid_command_not_sent(
    transport: SerialTransport,
    serial_factory: FakeSerialFactory,
    command: str,
) -> None:
    await transport.open()
    with pytest.raises(ValueError):
        await transport.execute(command, timeout_s=1.0)
    assert not serial_factory.ports[0].writes
    assert transport.state is TransportState.READY


@pytest.mark.asyncio
async def test_live_event_while_idle(transport, serial_factory):
    await transport.open()
    port = serial_factory.ports[0]
    port.inject_rx(b"EVENT E,1,100,2,0,1\n")
    assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEvent(1, 100, 2, 0, 1)
    assert port.writes == ()
    assert transport.event_queue_stats().consumed == 1


@pytest.mark.asyncio
async def test_live_events_interleaved_with_response(transport, serial_factory):
    serial_factory.on_write = lambda data: (
        b"EVENT E,1,100,2,0,1\nDATA\nEVENT L,1,3,7\nOK TEST 1\nEVENT E,1,200,7,0,1\n"
    )
    await transport.open()
    result = await transport.execute("TEST", timeout_s=1)
    assert result.records == ("DATA",)
    assert result.terminal.ok
    assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEvent(1, 100, 2, 0, 1)
    assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEventsLost(1, 3, 7)
    assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEvent(1, 200, 7, 0, 1)


@pytest.mark.asyncio
async def test_fragmented_idle_event_before_command(transport, serial_factory):
    serial_factory.on_write = lambda data: b"OK TEST 0\n"
    await transport.open()
    port = serial_factory.ports[0]
    port.inject_rx(b"EVENT E,1,100,")
    task = asyncio.create_task(transport.execute("TEST", timeout_s=1))
    try:
        await asyncio.sleep(0.05)
        assert not port.writes
        port.inject_rx(b"2,0,1\n")
        assert (await task).terminal.ok
        assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEvent(1, 100, 2, 0, 1)
    finally:
        if not task.done():
            task.cancel()
        await asyncio.gather(task, return_exceptions=True)


@pytest.mark.asyncio
async def test_idle_malformed_event_closes_receiver(transport, serial_factory):
    await transport.open()
    task = asyncio.create_task(transport.receive_event())
    await asyncio.sleep(0)
    serial_factory.ports[0].inject_rx(b"EVENT E,2,0,0,0,0\n")
    with pytest.raises(TransportConnectionError):
        await asyncio.wait_for(task, 1)
    assert transport.requires_resynchronization
    assert transport.state is TransportState.DESYNCHRONIZED


@pytest.mark.asyncio
async def test_event_receiver_close_and_reopen(transport, serial_factory):
    await transport.open()
    task = asyncio.create_task(transport.receive_event())
    await asyncio.sleep(0)
    await transport.close()
    with pytest.raises(TransportConnectionError):
        await asyncio.wait_for(task, 1)
    with pytest.raises(TransportConnectionError):
        await transport.receive_event()
    await transport.open()
    serial_factory.ports[-1].inject_rx(b"EVENT E,1,200,7,0,1\n")
    assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEvent(1, 200, 7, 0, 1)
    assert transport.event_queue_stats().received == 1


@pytest.mark.asyncio
async def test_idle_event_queue_overflow(serial_factory):
    transport = SerialTransport(
        SerialConfig(port="fake", event_queue_capacity=2, worker_poll_interval_s=0.01),
        serial_factory=serial_factory,
    )
    try:
        await transport.open()
        serial_factory.ports[0].inject_rx(
            b"EVENT E,1,0,0,0,1\nEVENT E,1,1,1,0,1\nEVENT E,1,2,2,0,1\n"
        )
        async with asyncio.timeout(1):
            while transport.event_queue_stats().received < 3:
                await asyncio.sleep(0.001)
        assert transport.event_queue_stats().dropped == 1
        assert (await transport.receive_event()).sequence == 1
        assert (await transport.receive_event()).sequence == 2
    finally:
        await transport.close()


@pytest.mark.asyncio
async def test_idle_partial_timeout_does_not_send(transport, serial_factory):
    await transport.open()
    port = serial_factory.ports[0]
    port.inject_rx(b"EVENT L,1,")
    with pytest.raises(TransportTimeoutError):
        await transport.execute("TEST", timeout_s=0.05)
    assert not port.writes
    assert not transport.requires_resynchronization
    port.inject_rx(b"0,1\n")
    assert await asyncio.wait_for(transport.receive_event(), 1) is not None


@pytest.mark.asyncio
async def test_transaction_timeout_wakes_event_consumer(transport, serial_factory):
    await transport.open()
    consumer = asyncio.create_task(transport.receive_event())
    await asyncio.sleep(0)
    with pytest.raises(TransportTimeoutError):
        await transport.execute("TEST", timeout_s=0.1)
    with pytest.raises(TransportConnectionError):
        await asyncio.wait_for(consumer, 1)
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_reopen_discards_buffered_notifications(transport, serial_factory):
    await transport.open()
    serial_factory.ports[0].inject_rx(b"EVENT L,1,1,2\n")
    async with asyncio.timeout(1):
        while transport.event_queue_stats().pending == 0:
            await asyncio.sleep(0.001)
    await transport.close()
    assert transport.event_queue_stats().pending == 1
    await transport.open()
    assert transport.event_queue_stats().pending == 0
    assert transport.event_queue_stats().received == 0
    serial_factory.ports[-1].inject_rx(b"EVENT L,1,3,4\n")
    assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEventsLost(1, 3, 4)


@pytest.mark.asyncio
async def test_partial_idle_non_event_cannot_become_response(transport, serial_factory):
    await transport.open()
    port = serial_factory.ports[0]
    port.inject_rx(b"STA")
    with pytest.raises((TransportCommunicationError, TransportSynchronizationError)):
        await transport.execute("TEST", timeout_s=1)
    assert not port.writes
    assert transport.requires_resynchronization


@pytest.mark.parametrize("capacity", [0, -1, True])
def test_invalid_event_queue_capacity(capacity):
    with pytest.raises(ValueError, match="event_queue_capacity"):
        SerialConfig(port="fake", event_queue_capacity=capacity)


@pytest.mark.asyncio
async def test_partial_event_after_terminal_preserved(transport, serial_factory):
    serial_factory.on_write = lambda data: b"OK TEST 0\nEVENT E,1,100,"
    await transport.open()
    result = await transport.execute("TEST", timeout_s=1)
    assert result.terminal.ok
    serial_factory.ports[0].inject_rx(b"2,0,1\n")
    assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEvent(1, 100, 2, 0, 1)


@pytest.mark.asyncio
async def test_partial_non_event_after_terminal_rejected(transport, serial_factory):
    serial_factory.on_write = lambda data: b"OK TEST 0\nEX"
    await transport.open()
    with pytest.raises(TransportCommunicationError):
        await transport.execute("TEST", timeout_s=1)
    assert transport.requires_resynchronization


@pytest.mark.asyncio
async def test_idle_byte_consumed_at_deadline_is_preserved():
    """A read that returns after the deadline must not lose its bytes."""
    waiting_for_byte = threading.Event()
    byte_consumed = threading.Event()
    release_read = threading.Event()

    class DelayedPort(FakeSerialPort):
        def read(self, size: int = 1) -> bytes:
            if size == 1 and self.timeout and self.timeout > 0:
                waiting_for_byte.set()
            data = super().read(size)
            if size == 1 and data == b"0":
                byte_consumed.set()
                if not release_read.wait(2):
                    raise RuntimeError("Test did not release serial read")
            return data

    port = DelayedPort()

    def factory(config: SerialConfig) -> SerialPort:
        port.bind_owner()
        return port

    transport = SerialTransport(
        SerialConfig(port="fake", worker_poll_interval_s=0.01),
        serial_factory=factory,
    )
    await transport.open()
    task = None
    try:
        port.inject_rx(b"EVENT L,1,")
        task = asyncio.create_task(transport.execute("TEST", timeout_s=0.3))
        # Wait until the worker has drained the initial prefix and is
        # waiting for the remainder of the idle line.
        assert await asyncio.to_thread(waiting_for_byte.wait, 1)
        port.inject_rx(b"0")
        assert await asyncio.to_thread(byte_consumed.wait, 1)
        with pytest.raises(TransportTimeoutError):
            await task
        release_read.set()
        port.inject_rx(b",1\n")
        assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEventsLost(1, 0, 1)
        assert not port.writes
        assert not transport.requires_resynchronization
    finally:
        release_read.set()
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
        await transport.close()
