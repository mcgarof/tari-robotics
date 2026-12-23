"""Tests for the thread-to-async notification bridge."""

import asyncio
import threading
from unittest.mock import patch

import pytest

from tari_engineering.transport.errors import TransportBusyError, TransportConnectionError
from tari_engineering.transport.event_receiver import AsyncEventReceiver
from tari_engineering.transport.events import LiveEvent


def event(sequence: int) -> LiveEvent:
    return LiveEvent(1, sequence, sequence, 0, 1)


@pytest.mark.asyncio
async def test_buffered_fifo():
    receiver = AsyncEventReceiver()
    assert receiver.put(event(1))
    assert receiver.put(event(2))
    assert await receiver.receive_event() == event(1)
    assert await receiver.receive_event() == event(2)
    assert receiver.event_queue_stats().consumed == 2
    receiver.close()


@pytest.mark.asyncio
async def test_thread_wakeup():
    receiver = AsyncEventReceiver()
    task = asyncio.create_task(receiver.receive_event())
    await asyncio.sleep(0)
    assert not task.done()
    assert await asyncio.to_thread(receiver.put, event(1))
    assert await asyncio.wait_for(task, 1) == event(1)
    receiver.close()


@pytest.mark.asyncio
async def test_burst_coalesces_wakeups():
    receiver = AsyncEventReceiver(4)
    task = asyncio.create_task(receiver.receive_event())
    await asyncio.sleep(0)
    loop = asyncio.get_running_loop()

    def produce():
        for sequence in range(1000):
            assert receiver.put(event(sequence))

    # Deliberately keep the loop from processing queued callbacks until
    # the producer has completed the whole burst.
    with patch.object(loop, "call_soon_threadsafe", wraps=loop.call_soon_threadsafe) as wake:
        thread = threading.Thread(target=produce)
        thread.start()
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert wake.call_count == 1

    assert await asyncio.wait_for(task, 1) == event(996)
    for sequence in range(997, 1000):
        assert await receiver.receive_event() == event(sequence)
    assert receiver.event_queue_stats().dropped == 996
    receiver.close()


@pytest.mark.asyncio
async def test_cancelled_consumer_preserves_buffer():
    receiver = AsyncEventReceiver()
    task = asyncio.create_task(receiver.receive_event())
    await asyncio.sleep(0)
    receiver.put(event(1))
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert await receiver.receive_event() == event(1)
    receiver.close()


@pytest.mark.asyncio
async def test_second_consumer_rejected():
    receiver = AsyncEventReceiver()
    first = asyncio.create_task(receiver.receive_event())
    await asyncio.sleep(0)
    with pytest.raises(TransportBusyError):
        await receiver.receive_event()
    receiver.put(event(2))
    assert await asyncio.wait_for(first, 1) == event(2)
    receiver.close()


@pytest.mark.asyncio
async def test_close_wakes_consumer():
    receiver = AsyncEventReceiver()
    task = asyncio.create_task(receiver.receive_event())
    await asyncio.sleep(0)
    await asyncio.to_thread(receiver.close)
    with pytest.raises(TransportConnectionError):
        await asyncio.wait_for(task, 1)
    receiver.close()
    assert not receiver.put(event(1))
    assert receiver.event_queue_stats().received == 0


@pytest.mark.asyncio
async def test_closed_receiver_rejects_buffered_events():
    receiver = AsyncEventReceiver()
    receiver.put(event(1))
    receiver.close()
    with pytest.raises(TransportConnectionError):
        await receiver.receive_event()
    assert receiver.event_queue_stats().pending == 1
    assert not receiver.put(event(2))


@pytest.mark.asyncio
async def test_new_connection_has_no_old_events():
    previous = AsyncEventReceiver()
    previous.put(event(1))
    previous.close()
    current = AsyncEventReceiver()
    current.put(event(2))
    assert await current.receive_event() == event(2)
    assert current.event_queue_stats().received == 1
    current.close()


@pytest.mark.asyncio
async def test_wrong_loop_rejected():
    receiver = AsyncEventReceiver()

    def other_loop():
        with pytest.raises(TransportConnectionError):
            asyncio.run(receiver.receive_event())

    await asyncio.to_thread(other_loop)
    receiver.close()


@pytest.mark.asyncio
async def test_multiple_wakeup_cycles():
    receiver = AsyncEventReceiver()
    for sequence in range(100):
        task = asyncio.create_task(receiver.receive_event())
        await asyncio.sleep(0)
        await asyncio.to_thread(receiver.put, event(sequence))
        assert await asyncio.wait_for(task, 1) == event(sequence)
    stats = receiver.event_queue_stats()
    assert stats.received == stats.consumed == 100
    assert stats.pending == stats.dropped == 0
    receiver.close()
