"""Cross-transport regressions under sustained request and event load."""

import asyncio

import pytest

from tari_engineering.transport.errors import (
    TransportCommunicationError,
    TransportConnectionError,
    TransportSynchronizationError,
)
from tari_engineering.transport.events import LiveEvent
from tari_engineering.transport.replay import ReplayTransport
from tari_engineering.transport.serial_config import SerialConfig
from tari_engineering.transport.serial_transport import SerialTransport
from tests.fakes.fake_serial_port import FakeSerialPort


def make_transport(kind, *, capacity=16):
    ports = []
    response = ("EVENT E,1,100,2,0,1", "DATA", "OK TEST 1")

    def factory(config):
        port = FakeSerialPort(on_write=lambda data: ("\n".join(response) + "\n").encode())
        port.bind_owner()
        ports.append(port)
        return port

    if kind == "serial":
        transport = SerialTransport(
            SerialConfig(
                port="fake",
                worker_poll_interval_s=0.001,
                event_queue_capacity=capacity,
                queue_capacity=8,
            ),
            serial_factory=factory,
        )

        def inject(sequence):
            ports[-1].inject_rx(f"EVENT E,1,0,{sequence},0,1\n".encode())

    else:
        transport = ReplayTransport({"TEST": response}, event_queue_capacity=capacity)

        def inject(sequence):
            transport.inject_event(f"EVENT E,1,0,{sequence},0,1")

    return transport, inject


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["serial", "replay"])
async def test_thousand_transactions_with_slow_consumer(kind):
    transport, _ = make_transport(kind)
    await transport.open()
    try:
        # Keep the consumer suspended for the entire burst.
        for _ in range(1000):
            result = await transport.execute("TEST", timeout_s=2)
            assert result.records == ("DATA",)
            assert result.terminal.ok

        stats = transport.event_queue_stats()
        assert (stats.received, stats.pending, stats.dropped) == (1000, 16, 984)
        for _ in range(16):
            assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEvent(
                1, 100, 2, 0, 1
            )
        stats = transport.event_queue_stats()
        assert stats.received == stats.consumed + stats.dropped
    finally:
        await transport.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["serial", "replay"])
async def test_concurrent_requests_and_idle_event_bursts(kind):
    transport, inject = make_transport(kind, capacity=64)
    await transport.open()
    consumed = []

    async def consume():
        for _ in range(400):
            consumed.append(await transport.receive_event())

    async def produce():
        for batch in range(100):
            for index in range(3):
                inject(batch * 3 + index)
            # Allow the consumer to make progress while requests are active.
            await asyncio.sleep(0.005)

    async def requests():
        for _ in range(25):
            result = await transport.execute("TEST", timeout_s=2)
            assert result.records == ("DATA",)

    consumer = asyncio.create_task(consume())
    try:
        await asyncio.gather(produce(), *(requests() for _ in range(4)))
        async with asyncio.timeout(2):
            while transport.event_queue_stats().received < 400:
                await asyncio.sleep(0.001)
        stats = transport.event_queue_stats()
        assert stats.received == 400
        assert stats.received == stats.pending + stats.consumed + stats.dropped
    finally:
        await transport.close()
        await asyncio.gather(consumer, return_exceptions=True)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["serial", "replay"])
async def test_repeated_cancel_and_reopen(kind):
    transport, inject = make_transport(kind)
    for sequence in range(20):
        await transport.open()
        try:
            assert transport.event_queue_stats().received == 0
            task = asyncio.create_task(transport.receive_event())
            await asyncio.sleep(0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            inject(sequence)
            assert await asyncio.wait_for(transport.receive_event(), 1) == LiveEvent(
                1, 0, sequence, 0, 1
            )
            task = asyncio.create_task(transport.receive_event())
            await asyncio.sleep(0)
            await transport.close()
            with pytest.raises(TransportConnectionError):
                await asyncio.wait_for(task, 1)
        finally:
            await transport.close()


@pytest.mark.asyncio
async def test_serial_malformed_notification_under_load():
    port = FakeSerialPort(
        on_write=lambda data: b"EVENT E,1,0,0,0,1\n" * 1000 + b"EVENT L,2,0,1\nOK TEST 0\n"
    )

    def factory(config):
        port.bind_owner()
        return port

    transport = SerialTransport(
        SerialConfig(port="fake", event_queue_capacity=8), serial_factory=factory
    )
    await transport.open()
    try:
        with pytest.raises(TransportCommunicationError):
            await transport.execute("TEST", timeout_s=2)
        assert transport.requires_resynchronization
        stats = transport.event_queue_stats()
        assert stats.received == 1000
        assert stats.pending == 8
        assert stats.dropped == 992
        with pytest.raises(TransportSynchronizationError):
            await transport.execute("TEST", timeout_s=1)
    finally:
        await transport.close()


@pytest.mark.parametrize("field", ["baudrate", "queue_capacity", "max_line_bytes"])
@pytest.mark.parametrize("value", [True, 1.5])
def test_serial_integer_configuration(field, value):
    with pytest.raises(ValueError, match=field):
        SerialConfig(port="fake", **{field: value})
