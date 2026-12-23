"""Bounded thread-safe queue of live debug notifications."""

from collections import deque
from dataclasses import dataclass
from threading import Lock

from tari_engineering.transport.events import LiveNotification

DEFAULT_EVENT_QUEUE_CAPACITY = 256


@dataclass(frozen=True, slots=True)
class EventQueueStats:
    """Atomic snapshot of queue occupancy and lifetime counters."""

    capacity: int
    pending: int
    received: int
    consumed: int
    dropped: int


class EventQueue:
    """FIFO queue with drop-oldest overflow and non-waiting operations.

    A short mutex protects both the queue and its counters. Producers never
    wait for free capacity, and consumers never wait for an available event.
    No callbacks or event-loop operations are performed under the mutex.
    """

    def __init__(self, capacity: int = DEFAULT_EVENT_QUEUE_CAPACITY) -> None:
        if type(capacity) is not int or capacity <= 0:
            raise ValueError("capacity must be a positive integer")

        self._capacity = capacity
        self._events: deque[LiveNotification] = deque(maxlen=capacity)
        self._lock = Lock()
        self._received = 0
        self._consumed = 0
        self._dropped = 0

    def put(self, event: LiveNotification) -> None:
        """Enqueue a notification, evicting the oldest if full."""
        with self._lock:
            if len(self._events) == self._capacity:
                self._dropped += 1
            self._events.append(event)
            self._received += 1

    def get_nowait(self) -> LiveNotification | None:
        """Consume the oldest notification, or return None if empty."""
        with self._lock:
            if not self._events:
                return None
            event = self._events.popleft()
            self._consumed += 1
            return event

    def stats(self) -> EventQueueStats:
        """Return a consistent snapshot without consuming notifications."""
        with self._lock:
            return EventQueueStats(
                capacity=self._capacity,
                pending=len(self._events),
                received=self._received,
                consumed=self._consumed,
                dropped=self._dropped,
            )
