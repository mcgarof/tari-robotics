"""Bridge live notifications from a worker thread to one async consumer."""

import asyncio
from threading import Lock

from tari_engineering.transport.errors import TransportBusyError, TransportConnectionError
from tari_engineering.transport.event_queue import (
    DEFAULT_EVENT_QUEUE_CAPACITY,
    EventQueue,
    EventQueueStats,
)
from tari_engineering.transport.events import LiveNotification


class AsyncEventReceiver:
    """One connection-scoped receiver, owned by its creating event loop.

    Producers and close() may run on any thread. Only receive_event() must
    run on the owning loop. The owner must close the receiver before
    releasing that loop. A closed receiver cannot be reopened.
    """

    def __init__(self, capacity: int = DEFAULT_EVENT_QUEUE_CAPACITY) -> None:
        self._loop = asyncio.get_running_loop()
        self._queue = EventQueue(capacity)
        self._lock = Lock()
        self._ready = asyncio.Event()
        self._wake_pending = False
        self._receiving = False
        self._closed = False

    def _schedule_wake_locked(self) -> None:
        if not self._wake_pending:
            self._loop.call_soon_threadsafe(self._wake)
            self._wake_pending = True

    def _wake(self) -> None:
        """Run on the owning loop; aggregate producer notifications."""
        with self._lock:
            self._wake_pending = False
            self._ready.set()

    def put(self, event: LiveNotification) -> bool:
        """Publish from any thread; return False after closure."""
        with self._lock:
            if self._closed:
                return False
            self._queue.put(event)
            if self._receiving:
                self._schedule_wake_locked()
            return True

    def close(self) -> None:
        """Reject new publications and wake a waiting consumer.

        Buffered events become inaccessible. Their final occupancy and
        counters remain available for diagnostics until this receiver is
        replaced or released.
        """
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._receiving:
                self._schedule_wake_locked()

    def event_queue_stats(self) -> EventQueueStats:
        """Return a consistent snapshot from any thread."""
        return self._queue.stats()

    async def receive_event(self) -> LiveNotification:
        """Wait without polling, rejecting a second concurrent consumer."""
        if asyncio.get_running_loop() is not self._loop:
            raise TransportConnectionError("Event receiver belongs to another event loop")

        with self._lock:
            if self._closed:
                raise TransportConnectionError("Event receiver is closed")
            if self._receiving:
                raise TransportBusyError("Another event consumer is active")
            self._receiving = True

        try:
            while True:
                with self._lock:
                    if self._closed:
                        raise TransportConnectionError("Event receiver is closed")
                    event = self._queue.get_nowait()
                    if event is not None:
                        return event
                    # Clear and check the queue under the same mutex used
                    # by put(), so a publication cannot lose its wakeup.
                    self._ready.clear()
                await self._ready.wait()
        finally:
            with self._lock:
                self._receiving = False
