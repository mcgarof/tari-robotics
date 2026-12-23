"""Tests for the bounded live notification queue."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from tari_engineering.transport.event_queue import EventQueue, EventQueueStats
from tari_engineering.transport.events import LiveEvent, LiveEventsLost


def make_event(sequence: int) -> LiveEvent:
    return LiveEvent(1, sequence, sequence, 0, 1)


def test_initial_state():
    queue = EventQueue()
    assert queue.stats() == EventQueueStats(256, 0, 0, 0, 0)
    assert queue.get_nowait() is None
    assert queue.stats() == EventQueueStats(256, 0, 0, 0, 0)


@pytest.mark.parametrize("capacity", [0, -1, True, 1.5, None])
def test_invalid_capacity(capacity):
    with pytest.raises(ValueError, match="capacity"):
        EventQueue(capacity)


def test_fifo_and_firmware_loss_notification():
    queue = EventQueue(3)
    notifications = (make_event(1), LiveEventsLost(1, 2, 5), make_event(5))
    for notification in notifications:
        queue.put(notification)

    assert queue.stats() == EventQueueStats(3, 3, 3, 0, 0)
    assert tuple(queue.get_nowait() for _ in notifications) == notifications
    assert queue.get_nowait() is None
    assert queue.stats() == EventQueueStats(3, 0, 3, 3, 0)


@pytest.mark.parametrize("capacity", [1, 2, 256])
def test_drop_oldest(capacity):
    queue = EventQueue(capacity)
    for sequence in range(capacity + 5):
        queue.put(make_event(sequence))

    assert queue.stats() == EventQueueStats(capacity, capacity, capacity + 5, 0, 5)
    assert tuple(queue.get_nowait() for _ in range(capacity)) == tuple(
        make_event(sequence) for sequence in range(5, capacity + 5)
    )
    assert queue.stats() == EventQueueStats(capacity, 0, capacity + 5, capacity, 5)


def test_interleaved_put_and_get():
    queue = EventQueue(2)
    queue.put(make_event(1))
    queue.put(make_event(2))
    assert queue.get_nowait() == make_event(1)
    queue.put(make_event(3))
    queue.put(make_event(4))
    assert queue.get_nowait() == make_event(3)
    assert queue.get_nowait() == make_event(4)
    assert queue.stats() == EventQueueStats(2, 0, 4, 3, 1)


def test_stats_are_snapshots():
    queue = EventQueue(2)
    before = queue.stats()
    queue.put(make_event(1))
    assert before == EventQueueStats(2, 0, 0, 0, 0)
    assert queue.stats() == EventQueueStats(2, 1, 1, 0, 0)


def test_concurrent_producers():
    queue = EventQueue(64)

    def produce(start):
        for sequence in range(start, start + 1000):
            queue.put(make_event(sequence))

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(produce, range(0, 4000, 1000)))

    assert queue.stats() == EventQueueStats(64, 64, 4000, 0, 3936)
    remaining = [queue.get_nowait() for _ in range(64)]
    assert len(set(remaining)) == 64
    assert None not in remaining
    assert queue.stats() == EventQueueStats(64, 0, 4000, 64, 3936)


def test_concurrent_producer_and_consumer():
    queue = EventQueue(32)
    finished = Event()

    def produce():
        try:
            for sequence in range(10000):
                queue.put(make_event(sequence))
        finally:
            finished.set()

    def consume():
        sequences = []
        while True:
            notification = queue.get_nowait()
            if notification is not None:
                sequences.append(notification.sequence)
            elif finished.is_set():
                # Recheck after observing completion of the producer.
                notification = queue.get_nowait()
                if notification is None:
                    return sequences
                sequences.append(notification.sequence)
            stats = queue.stats()
            assert 0 <= stats.pending <= stats.capacity
            assert stats.received == stats.pending + stats.consumed + stats.dropped

    with ThreadPoolExecutor(max_workers=2) as executor:
        consumer = executor.submit(consume)
        producer = executor.submit(produce)
        producer.result(timeout=5)
        sequences = consumer.result(timeout=5)

    assert sequences == sorted(set(sequences))
    assert sequences[-1] == 9999
    stats = queue.stats()
    assert stats.pending == 0
    assert stats.received == 10000
    assert stats.consumed == len(sequences)
    assert stats.consumed + stats.dropped == stats.received
